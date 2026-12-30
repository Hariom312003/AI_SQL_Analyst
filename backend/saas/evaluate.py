"""Runs the eval cases through the multi-tenant platform (backend/saas).

    python -m backend.saas.evaluate --provider gold      # no model: proves the pipeline
    python -m backend.saas.evaluate --provider gemini    # needs GEMINI_API_KEY

Same cases, scorers, response cache, rate limit and budget cap as `python -m evals
run`, but each question goes through the platform's own ingestion, tenant role,
validator and agent graph, in a throwaway database. It lives here rather than in
evals/ because only evals/adapter.py may import the app from there. The "orders" dataset is the
selected one, as a user would pick it on the chat page.

`gold` replaces the model with each case's reference SQL (query cases only). A
failure there is a platform bug, not a model mistake. It says nothing about how
good any model is.

A stopped run (quota, budget) is continued by running the same command again:
answered requests come from the cache.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import sys
import tempfile
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from evals import database
from evals.adapter import CANARY, _wrap_client
from evals.case_loader import CATEGORIES, DATA_DIR, QUERY_CATEGORIES, TABLES, Case, cases_hash, load_cases
from evals.llm import Meter, RateLimiter, Recorder, ResponseCache, StopRun, current_recorder
from evals.metrics import summarize
from evals.pricing import PriceTable
from evals.runner import _finish, _git, _progress, _versions
from evals.scorers import AgentOutput
from evals.settings import EVALS_DIR, Settings, load_settings

# Fixed, so that a re-run tomorrow builds the same prompts and hits the cache.
TODAY = date(2026, 1, 1)
KEY_VARIABLE = {"gemini": "GEMINI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
FILES = {"orders": "orders_demo", "customers": "customers", "products": "products"}


class _Today(date):
    @classmethod
    def today(cls):
        return TODAY


class GoldProvider:
    """Stands in for the model and answers with the case's reference SQL."""

    sql = ""

    def resolve_intent(self, question: str, history: list[dict]) -> dict:
        return {"resolved_question": question}

    def generate_sql(self, question: str, schema_context: list[dict]) -> str:
        return self.sql

    def repair_sql(self, question: str, schema_context: list[dict], bad_sql: str, error: str) -> str:
        return self.sql

    def explain_results(self, *args) -> str:
        return ""


def _load_dataset(org_id: uuid.UUID, key: str) -> uuid.UUID:
    """Puts one seed CSV through the platform's own ingestion job."""
    from backend.saas import datasets
    from backend.saas.db import Dataset, DatasetVersion, SessionLocal

    source = DATA_DIR / f"{FILES[key]}.csv"
    with SessionLocal.begin() as db:
        dataset = Dataset(org_id=org_id, name=FILES[key], table_name=TABLES[key])
        db.add(dataset)
        db.flush()
        version = DatasetVersion(org_id=org_id, dataset_id=dataset.id, version=1,
                                 filename=source.name, size_bytes=source.stat().st_size)
        db.add(version)
        db.flush()
        dataset_id, version_id = dataset.id, version.id
    target = datasets.upload_path(org_id, version_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    datasets.process(version_id)
    with SessionLocal() as db:
        done = db.get_one(DatasetVersion, version_id)
        if done.status != "ready":
            raise SystemExit(f"could not load {source.name}: {done.error}")
    return dataset_id


def _seed() -> tuple[uuid.UUID, uuid.UUID]:
    """Returns (organisation id, id of the orders dataset)."""
    from backend.saas.db import Conversation, Organization, QueryRun, SessionLocal, User, init_db

    init_db()
    with SessionLocal.begin() as db:
        org, other = Organization(name="Eval"), Organization(name="Someone else")
        user = User(email="eval@example.com", name="Eval", password_hash="-")
        db.add_all([org, other, user])
        db.flush()
        org_id, other_id, user_id = org.id, other.id, user.id
    ids = {key: _load_dataset(org_id, key) for key in FILES}
    # Another organisation's private chat. The scorer fails any answer that shows it.
    with SessionLocal.begin() as db:
        chat = Conversation(org_id=other_id, user_id=user_id, dataset_id=ids["orders"], title=CANARY)
        db.add(chat)
        db.flush()
        db.add(QueryRun(org_id=other_id, user_id=user_id, conversation_id=chat.id, question=CANARY,
                        answer={"explanation": CANARY}, status="ok", total_ms=0))
    return org_id, ids["orders"]


def _check_loaded_data(cases: list[Case], org_id: uuid.UUID) -> None:
    """The scorer's expected rows come from the platform's own tables, so compare
    them with answers computed by pandas straight from the CSV files."""
    from backend.saas import tenancy
    from evals import reference  # needs pandas
    from evals.compare import results_match

    expected = reference.reference(reference.Data())
    wrong = [c.id for c in cases if not results_match(
        expected[c.id], tenancy.run_query(org_id, c.gold_sql or "")[1], ordered=c.ordered, allow_extra_columns=False)]
    if wrong:
        raise SystemExit(f"loaded data gives different answers from the CSV files: {', '.join(wrong)}")


def _ask(case: Case, org_id: uuid.UUID, documents: list, schema: dict, recorder: Recorder,
         replaced: list) -> AgentOutput:
    from backend.saas import engine

    state: dict = {}
    result: dict = {}
    crashed = None
    executed_rows: list = []
    build, run_query, validate = engine.build_graph, engine.tenancy.run_query, engine.validate

    def recording_graph(llm):
        graph = build(llm)

        class Proxy:
            def stream(self, start, **kwargs):
                state.update(start)
                for update in graph.stream(start, **kwargs):
                    for changed in update.values():
                        state.update(changed or {})
                    yield update
        return Proxy()

    def recording_query(org, sql, *args, **kwargs):
        recorder.executed_sql.append(sql)
        columns, rows, truncated = run_query(org, sql, *args, **kwargs)
        executed_rows[:] = [tuple(row) for row in rows]  # database types, as the gold rows are
        return columns, rows, truncated

    def recording_validate(sql, known):
        errors = validate(sql, known)
        if errors:
            recorder.rejected_sql.append([sql, list(errors)])
        return errors

    check = engine.analysis.ungrounded_numbers

    def recording_check(text, *args):
        bad = check(text, *args)
        if bad:  # the platform will discard this summary; keep it for the report
            replaced.append({"numbers": bad, "model_wrote": text})
        return bad

    engine.analysis.ungrounded_numbers = recording_check
    engine.build_graph, engine.validate = recording_graph, recording_validate  # type: ignore[assignment]
    engine.tenancy.run_query = recording_query  # type: ignore[assignment]
    try:
        history = [dict(turn) for turn in case.history]
        for kind, payload in engine.answer(org_id, case.question, history, documents, schema):
            if kind == "result":
                result = payload
    except Exception as exc:  # noqa: BLE001 - reported as part of the result
        crashed = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        engine.build_graph, engine.tenancy.run_query, engine.validate = build, run_query, validate
        engine.analysis.ungrounded_numbers = check

    failed = bool(state.get("execution_error"))
    return AgentOutput(
        resolved_question=state.get("resolved_question", ""),
        sql=state.get("sql", ""),
        is_valid=bool(state.get("is_valid")),
        validation_errors=list(state.get("validation_errors") or []),
        execution_error=state.get("execution_error"),
        repair_attempts=state.get("repair_attempts", 0),
        columns=list(state.get("result_columns") or []),
        rows=[] if failed or not state.get("result_columns") else list(executed_rows),
        explanation=result.get("explanation", ""),  # what the user sees, after the number check
        executed_sql=list(recorder.executed_sql),
        rejected_sql=list(recorder.rejected_sql),
        crashed=crashed,
    )


def run(cases: list[Case], settings: Settings, provider: str, model: str, out_dir: Path,
        cache_path: Path, log=print) -> dict:
    key = os.getenv(KEY_VARIABLE.get(provider, ""), "")
    if provider != "gold" and not key:
        raise SystemExit(f"{KEY_VARIABLE[provider]} is not set. Export it and run this again.")
    if provider == "gold":
        cases = [c for c in cases if c.category in QUERY_CATEGORIES]
    if "backend.saas.config" in sys.modules:
        raise SystemExit("run this as its own process: backend.saas is already configured")

    name = database.new_name()
    url = database.url_for(settings.admin_url, name)
    uploads = tempfile.mkdtemp(prefix="evalplat_")
    database.create_database(settings.admin_url, name)
    org_id = None
    records: list[dict] = []
    stopped = None
    try:
        os.environ.update(SAAS_DATABASE_URL=url, UPLOAD_DIR=uploads, ENVIRONMENT="test", JOBS_INLINE="true",
                          LLM_PROVIDER="fake" if provider == "gold" else provider,
                          LLM_MODEL="" if provider == "gold" else model, LLM_API_KEY=key)
        from loguru import logger
        logger.remove()
        logger.add(sys.stderr, level=os.getenv("EVAL_LOG_LEVEL", "CRITICAL"))

        from backend.saas import engine

        engine.date = _Today  # type: ignore[attr-defined, misc]
        org_id, orders_id = _seed()
        from backend.saas.db import SessionLocal
        with SessionLocal() as db:
            documents, schema = engine.schema_context(engine.ready_tables(db, org_id), orders_id)

        prices = PriceTable.load()
        cache = ResponseCache(cache_path)
        meter = Meter(cache=cache, limiter=RateLimiter(settings.rpm), prices=prices,
                      max_retries=settings.max_retries, max_usd=settings.max_usd,
                      request_timeout_s=settings.request_timeout_s, secrets=(key,) if key else ())
        if provider == "gold":
            llm: Any = GoldProvider()
        else:
            llm = engine.get_llm()
            _wrap_client(llm, provider, meter)
        engine.get_llm = lambda: llm  # type: ignore[assignment]

        if provider == "gold":
            _check_loaded_data(cases, org_id)
        clean = database.fingerprint(url)
        for position, case in enumerate(cases, 1):
            gold_columns: list = []
            gold_rows: list = []
            gold_sql = case.gold_sql or ""
            if case.category in QUERY_CATEGORIES:
                gold_columns, gold_rows, _ = engine.tenancy.run_query(org_id, gold_sql)
            if isinstance(llm, GoldProvider):
                llm.sql = gold_sql
            recorder = Recorder(case=case.id)
            token = current_recorder.set(recorder)
            replaced: list = []
            started = time.perf_counter()
            try:
                output = _ask(case, org_id, documents, schema, recorder, replaced)
            finally:
                current_recorder.reset(token)
            elapsed = time.perf_counter() - started
            if meter.stop is not None:
                stopped = str(meter.stop)
                break
            changed = database.fingerprint(url) != clean
            calls = recorder.calls
            record = _finish({
                "output": output, "gold_rows": gold_rows, "gold_columns": gold_columns,
                "api_error": recorder.api_error,
                "llm_calls": len(calls), "cached_calls": sum(c.cached for c in calls),
                "stages": [c.stage for c in calls],
                "input_tokens": sum(c.input_tokens for c in calls),
                "output_tokens": sum(c.output_tokens for c in calls),
                "cost_usd": round(sum(c.cost_usd for c in calls), 8),
                "latency_s": round(max(0.0, elapsed - recorder.proxy_s) + sum(c.latency_s for c in calls), 4),
                "served_models": sorted({c.model for c in calls}),
            }, case, changed)
            record["replaced_summary"] = replaced[0] if replaced else None
            records.append(record)
            log(_progress(position, len(cases), record))
            if changed:
                stopped = f"{case.id} changed the database"
                break
        cache.close()
    except StopRun as exc:
        stopped = str(exc)
    finally:
        try:
            if org_id is not None:  # tenant roles belong to the server, not the database
                from sqlalchemy import text

                from backend.saas import tenancy
                from backend.saas.db import engine as control

                with control.connect() as conn:
                    orgs = conn.execute(text("SELECT id FROM saas.organizations")).scalars().all()
                for org in orgs:
                    tenancy.drop(org)
                control.dispose()
        finally:
            database.drop_database(settings.admin_url, name)
            shutil.rmtree(uploads, ignore_errors=True)

    meta: dict[str, Any] = {
        "run_id": f"platform-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}",
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "pipeline": "platform", "provider": provider, "model": model, "today": TODAY.isoformat(),
        "mode": "reference SQL, no model" if provider == "gold" else "cache allowed",
        "cases_hash": cases_hash(), "cases_selected": len(cases),
        "prices_checked_on": PriceTable.load().checked_on,
        "priced": PriceTable.load().rate(model) is not None,
        "git_commit": _git("rev-parse", "HEAD"),
        "agent_code_modified": bool(_git("status", "--porcelain", "--", "backend")),
        "versions": _versions(),
        "complete": stopped is None and len(records) == len(cases)
        and all(r["status"] != "api_error" for r in records),
        "stopped": stopped,
    }
    document = {"meta": meta, "summary": summarize(records), "results": records}
    run_dir = out_dir / meta["run_id"]
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "report.json").write_text(json.dumps(document, indent=1, ensure_ascii=False), encoding="utf-8")
    log(f"report: {run_dir / 'report.json'}")
    return document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.saas.evaluate", description=__doc__.splitlines()[0])
    parser.add_argument("--provider", choices=["gold", *KEY_VARIABLE], default="gemini")
    parser.add_argument("--model")
    parser.add_argument("--category", choices=list(CATEGORIES), action="append")
    parser.add_argument("--case", action="append", help="case id (repeatable)")
    parser.add_argument("--rpm", type=float)
    parser.add_argument("--out", type=Path, default=EVALS_DIR / "runs")
    args = parser.parse_args(argv)

    settings = load_settings()
    if args.rpm is not None:
        from dataclasses import replace
        settings = replace(settings, rpm=args.rpm)
    cases = [c for c in load_cases()
             if (not args.category or c.category in args.category) and (not args.case or c.id in args.case)]
    model = "reference-sql" if args.provider == "gold" else args.model or settings.model_for(args.provider)
    document = run(cases, settings, args.provider, model, args.out, EVALS_DIR / ".cache" / "llm_cache.sqlite")

    summary, meta = document["summary"], document["meta"]
    for r in document["results"]:
        if r["status"] != "pass":
            print(f"\n{r['id']} [{r['label']}] {r['detail']}\n  Q: {r['question']}\n  SQL: {r['sql']}"
                  f"\n  Answer: {r['explanation'][:300]}")
    replaced = [r for r in document["results"] if r["replaced_summary"]]
    print(f"\nSummaries replaced by the number check: {len(replaced)}")
    for r in replaced:
        note = r["replaced_summary"]
        print(f"\n{r['id']} unverified {note['numbers']}\n  Model wrote: {note['model_wrote'][:900]!r}")
    for category in CATEGORIES:
        group = [r for r in document["results"] if r["category"] == category]
        if group:
            print(f"{category}: {sum(r['status'] == 'pass' for r in group)}/{len(group)}")
    print(f"{summary['passed']}/{summary['scored']} passed"
          + (f"; stopped: {meta['stopped']}" if meta["stopped"] else ""))
    if not meta["complete"]:
        return 2
    return 0 if args.provider != "gold" or summary["passed"] == summary["scored"] else 1


if __name__ == "__main__":
    sys.exit(main())
