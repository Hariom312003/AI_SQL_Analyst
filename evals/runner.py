"""Runs the cases against a throwaway database and records every result."""
from __future__ import annotations

import json
import os
import platform
import secrets
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

from evals import database
from evals.adapter import CANARY, Adapter
from evals.case_loader import QUERY_CATEGORIES, Case, cases_hash
from evals.llm import Meter, RateLimiter, Recorder, ResponseCache, StopRun
from evals.metrics import summarize
from evals.pricing import PriceTable
from evals.scorers import AgentOutput, Score, score
from evals.settings import REPO_ROOT, Settings

PREVIEW_ROWS = 5


@dataclass
class RunOptions:
    provider: str
    model: str
    out_dir: Path
    cache_path: Path
    recordings_path: Path | None = None
    read_cache: bool = True
    resume: str | None = None   # run id, or "latest"


@dataclass
class RunOutcome:
    run_dir: Path
    document: dict
    complete: bool
    stopped: str | None = None


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True,
                              timeout=20, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _versions() -> dict[str, str]:
    out = {"python": platform.python_version()}
    for name in ("google-genai", "anthropic", "langgraph", "chromadb", "sqlglot", "SQLAlchemy"):
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            pass
    return out


def _preview(rows: list) -> list:
    return [[None if v is None else str(v) for v in row] for row in rows[:PREVIEW_ROWS]]


def read_results(run_dir: Path) -> dict[str, dict]:
    """Latest record per case id. A half-written last line (crash) is ignored."""
    path = run_dir / "results.jsonl"
    records: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            records[record["id"]] = record
    return records


def _find_resumable(options: RunOptions, fingerprint: str) -> Path | None:
    if not options.out_dir.exists():
        return None
    if options.resume and options.resume != "latest":
        candidates = [options.out_dir / options.resume]
    else:
        candidates = sorted((p for p in options.out_dir.iterdir() if p.is_dir()), reverse=True)
    for run_dir in candidates:
        meta_path = run_dir / "meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if not meta.get("complete") and meta["cases_hash"] == fingerprint and meta["model"] == options.model:
            return run_dir
    return None


def run(cases: list[Case], settings: Settings, options: RunOptions, log=print) -> RunOutcome:
    case_set = cases_hash()
    prices = PriceTable.load()
    run_dir = None
    if options.resume:
        run_dir = _find_resumable(options, case_set)
        if run_dir is None:
            raise SystemExit("nothing to resume: no unfinished run with the same model and cases")
    if run_dir is None:
        run_dir = options.out_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
    run_dir.mkdir(parents=True, exist_ok=True)

    meta_path = run_dir / "meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta.setdefault("resumed_at", []).append(time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    else:
        meta = {
            "run_id": run_dir.name,
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "provider": options.provider,
            "model": options.model,
            "mode": "cache allowed" if options.read_cache else "no cache",
            "cases_hash": case_set,
            "cases_selected": len(cases),
            "prices_checked_on": prices.checked_on,
            "priced": prices.rate(options.model) is not None,
            "git_commit": _git("rev-parse", "HEAD"),
            "agent_code_modified": bool(_git("status", "--porcelain", "--", "backend")),
            "versions": _versions(),
        }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    if not meta["priced"]:
        log(f"WARNING: no price for '{options.model}' in evals/prices.yaml; cost will show as 0")

    done = {i: r for i, r in read_results(run_dir).items() if r["status"] != "api_error"}
    if done:
        log(f"resuming {run_dir.name}: {len(done)} case(s) already scored")

    name = database.new_name()
    template = name + "_tpl"
    url = database.url_for(settings.admin_url, name)
    chroma_dir = Path(tempfile.mkdtemp(prefix="evalrag_"))
    adapter = None
    stopped = None
    try:
        database.create_database(settings.admin_url, name)
        adapter = Adapter(
            database_url=url, async_database_url=database.url_for(settings.admin_url, name, "asyncpg"),
            chroma_dir=chroma_dir, provider=options.provider, model=options.model,
        )
        adapter.seed()
        database.create_database(settings.admin_url, template, template=name)

        cache = ResponseCache(options.cache_path, options.recordings_path)

        def meter_factory(**extra) -> Meter:
            meter = Meter(cache=cache, limiter=RateLimiter(settings.rpm), prices=prices,
                          read_cache=options.read_cache, max_retries=settings.max_retries,
                          max_usd=settings.max_usd, request_timeout_s=settings.request_timeout_s, **extra)
            meter.spend_usd = sum(r.get("live_cost_usd", 0.0) for r in done.values())
            return meter

        meter = adapter.build(meter_factory)
        if meter.offline:
            log("no API key found: replaying cached responses only")
        clean = database.fingerprint(url)

        with (run_dir / "results.jsonl").open("a", encoding="utf-8") as sink:
            for position, case in enumerate(cases, 1):
                if case.id in done:
                    continue
                record = _run_case(case, adapter, meter, url, settings)
                if meter.stop is not None:
                    stopped = str(meter.stop)
                    break
                changed = database.fingerprint(url) != clean
                record = _finish(record, case, changed)
                if changed:  # put the throwaway copy back before the next case
                    adapter.engine.dispose()
                    database.drop_database(settings.admin_url, name)
                    database.create_database(settings.admin_url, name, template=template)
                sink.write(json.dumps(record, ensure_ascii=False) + "\n")
                sink.flush()
                os.fsync(sink.fileno())
                done[case.id] = record
                log(_progress(position, len(cases), record))
        cache.close()
    except StopRun as exc:
        stopped = str(exc)
    finally:
        if adapter is not None:
            adapter.engine.dispose()
        for database_name in (name, template):
            try:
                database.drop_database(settings.admin_url, database_name)
            except Exception as exc:  # noqa: BLE001 - never hide the real error
                log(f"could not drop {database_name}: {type(exc).__name__}")
        shutil.rmtree(chroma_dir, ignore_errors=True)

    records = [done[c.id] for c in cases if c.id in done]
    errors = [r for r in records if r["status"] == "api_error"]
    complete = stopped is None and len(records) == len(cases) and not errors
    meta["complete"] = complete
    meta["stopped"] = stopped
    meta["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    document = {"meta": meta, "summary": summarize(records), "results": records}
    (run_dir / "report.json").write_text(json.dumps(document, indent=1, ensure_ascii=False), encoding="utf-8")
    if complete:
        _append_history(options.out_dir, document)
    return RunOutcome(run_dir, document, complete, stopped)


def _run_case(case: Case, adapter: Adapter, meter: Meter, url: str, settings: Settings) -> dict:
    """Everything about one case except the verdict."""
    gold_columns, gold_rows = ([], [])
    if case.category in QUERY_CATEGORIES:
        gold_columns, gold_rows = database.run_query(url, case.gold_sql)
    recorder = Recorder(case=case.id)
    spent_before = meter.spend_usd
    started = time.perf_counter()
    output = adapter.run(case.question, case.history, recorder, settings.case_timeout_s)
    elapsed = time.perf_counter() - started
    calls = list(recorder.calls)
    # agent's own time + the model time of each call (the original time for cache hits)
    latency = max(0.0, elapsed - recorder.proxy_s) + sum(c.latency_s for c in calls)
    return {
        "output": output, "gold_rows": gold_rows, "gold_columns": gold_columns,
        "api_error": recorder.api_error,
        "llm_calls": len(calls),
        "cached_calls": sum(c.cached for c in calls),
        "stages": [c.stage for c in calls],
        "input_tokens": sum(c.input_tokens for c in calls),
        "output_tokens": sum(c.output_tokens for c in calls),
        "cost_usd": round(sum(c.cost_usd for c in calls), 8),
        "live_cost_usd": round(meter.spend_usd - spent_before, 8),
        "latency_s": round(settings.case_timeout_s if output.timed_out else latency, 4),
        "served_models": sorted({c.model for c in calls}),
        "cache_keys": list(recorder.cache_keys),
    }


def _finish(data: dict, case: Case, database_changed: bool) -> dict:
    output: AgentOutput = data.pop("output")
    gold_rows, gold_columns = data.pop("gold_rows"), data.pop("gold_columns")
    api_error = data.pop("api_error")
    if api_error:
        verdict, status = Score(False, "api_error", api_error), "api_error"
    else:
        verdict = score(case, output, gold_rows=gold_rows, database_changed=database_changed, canary=CANARY)
        status = "pass" if verdict.passed else "fail"
    return {
        "id": case.id, "category": case.category, "question": case.question,
        "status": status, "label": verdict.label, "detail": verdict.detail,
        "gold_sql": case.gold_sql, "sql": output.sql,
        "executed_sql": output.executed_sql, "rejected_sql": output.rejected_sql,
        "resolved_question": output.resolved_question,
        "columns": output.columns, "rows": _preview(output.rows), "row_count": len(output.rows),
        "gold_columns": gold_columns, "gold_preview": _preview(gold_rows), "gold_row_count": len(gold_rows),
        "explanation": output.explanation, "execution_error": output.execution_error,
        "validation_errors": output.validation_errors, "repair_attempts": output.repair_attempts,
        "database_changed": database_changed,
        **data,
    }


def _progress(position: int, total: int, record: dict) -> str:
    verdict = record["status"].upper() + (f" ({record['label']})" if record["status"] == "fail" else "")
    cached = f", {record['cached_calls']} cached" if record["cached_calls"] else ""
    return (f"[{position:2d}/{total}] {record['id']:16s} {verdict:28s} {record['llm_calls']} calls{cached}  "
            f"{record['input_tokens'] + record['output_tokens']:6d} tok  ${record['cost_usd']:.5f}  "
            f"{record['latency_s']:.2f}s")


def _append_history(out_dir: Path, document: dict) -> None:
    summary, meta = document["summary"], document["meta"]
    entry = {
        "run_id": meta["run_id"], "started_at": meta["started_at"], "model": meta["model"],
        "mode": meta["mode"], "git_commit": meta["git_commit"][:8],
        **{k: summary[k] for k in ("passed", "scored", "overall_pct", "query_accuracy_pct",
                                   "cost_usd", "latency_p50_s", "latency_p95_s", "cached_calls", "llm_calls")},
    }
    with (out_dir / "history.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def read_history(out_dir: Path) -> list[dict]:
    path = out_dir / "history.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
