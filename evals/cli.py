"""Command line: python -m evals <run|verify|report|compare|gate|set-baseline|prove-gate>."""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import replace
from pathlib import Path

from evals import gate as gate_module
from evals import report
from evals.case_loader import CATEGORIES, load_cases
from evals.settings import EVALS_DIR, load_settings

DEFAULT_OUT = EVALS_DIR / "runs"
DEFAULT_CACHE = EVALS_DIR / ".cache" / "llm_cache.sqlite"
DEFAULT_BASELINE = EVALS_DIR / "baseline.json"
DEFAULT_RECORDINGS = EVALS_DIR / "recordings.sqlite"
BASELINE_FIELDS = ("id", "category", "status", "label", "cost_usd", "latency_s",
                   "llm_calls", "cached_calls", "input_tokens", "output_tokens", "served_models")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m evals", description="Evaluate AI SQL Analyst.")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run the cases against the real agent")
    run.add_argument("--provider", choices=["gemini", "anthropic"])
    run.add_argument("--model")
    run.add_argument("--category", choices=list(CATEGORIES), action="append")
    run.add_argument("--case", action="append", help="case id (repeatable)")
    run.add_argument("--no-cache", action="store_true", help="always call the API (responses are still stored)")
    run.add_argument("--resume", nargs="?", const="latest", help="continue an unfinished run (default: latest)")
    run.add_argument("--max-usd", type=float, help="budget cap for live calls, at list price")
    run.add_argument("--rpm", type=float, help="API requests per minute")
    run.add_argument("--gate", action="store_true", help="compare with the baseline and exit 1 on regression")

    verify = commands.add_parser("verify", help="check every gold query (no LLM needed)")
    verify.add_argument("--review", type=Path, help="also write CASES_REVIEW.md here")

    rep = commands.add_parser("report", help="rebuild the HTML report of a run")
    rep.add_argument("run", nargs="?", default="latest")

    compare = commands.add_parser("compare", help="compare two runs")
    compare.add_argument("older")
    compare.add_argument("newer")

    check = commands.add_parser("gate", help="apply the build gate to a finished run")
    check.add_argument("run", nargs="?", default="latest")

    base = commands.add_parser("set-baseline", help="make a complete run the new baseline")
    base.add_argument("run", nargs="?", default="latest")

    broken = commands.add_parser("prove-gate", help="break a temporary copy and check the gate fails")
    broken.add_argument("--break", dest="break_name", default="trim-rows",
                        choices=["trim-rows", "row-cap", "read-only"])

    for sub in (run, rep, compare, check, base, broken):
        sub.add_argument("--out", type=Path, default=DEFAULT_OUT, help="runs directory")
        sub.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    for sub in (run, base, broken):
        sub.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
        sub.add_argument("--recordings", type=Path, default=DEFAULT_RECORDINGS,
                         help="committed responses used to replay the baseline")
    return parser


def _find_report(run: str, out_dir: Path) -> Path:
    direct = Path(run)
    for candidate in (direct, direct / "report.json", out_dir / run / "report.json"):
        if candidate.is_file():
            return candidate
    if run == "latest" and out_dir.exists():
        reports = sorted(out_dir.glob("*/report.json"))
        if reports:
            return reports[-1]
    raise SystemExit(f"no report found for '{run}' (looked in {out_dir})")


def _load_baseline(path: Path) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _publish(run_dir: Path, document: dict, out_dir: Path, result) -> None:
    """Writes report.html and summary.md, and the GitHub job summary in CI."""
    from evals.runner import read_history

    (run_dir / "report.html").write_text(report.to_html(document, read_history(out_dir), result), encoding="utf-8")
    markdown = report.to_markdown(document, result)
    (run_dir / "summary.md").write_text(markdown, encoding="utf-8")
    if result is not None:
        (run_dir / "gate.json").write_text(json.dumps(result.__dict__, indent=2), encoding="utf-8")
    if summary_file := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(summary_file, "a", encoding="utf-8") as handle:
            handle.write(markdown)


def _print_gate(result) -> None:
    for failure in result.failures:
        print(f"  FAIL: {failure}")
    for note in result.notes:
        print(f"  note: {note}")
    print(f"  newly broken: {', '.join(result.newly_broken) or 'none'}")
    print(f"  newly fixed:  {', '.join(result.newly_fixed) or 'none'}")
    print("BUILD GATE " + ("PASSED" if result.passed else "FAILED"))


def _print_summary(summary: dict) -> None:
    print(f"\noverall {summary['passed']}/{summary['scored']} ({summary['overall_pct']}%)  "
          f"query accuracy {summary['query_accuracy_pct']}%  api errors {summary['api_errors']}")
    for category, value in summary["by_category"].items():
        print(f"  {category:13s} {value['passed']:2d}/{value['total']:2d}  {value['pct']}%")
    print(f"failures: {summary['failure_labels'] or 'none'}")
    print(f"tokens {summary['input_tokens']} in / {summary['output_tokens']} out  cost ${summary['cost_usd']:.4f} "
          f"(list price)  latency p50 {summary['latency_p50_s']}s p95 {summary['latency_p95_s']}s")
    print(f"LLM calls {summary['llm_calls']} ({summary['cached_calls']} from cache)")


def _run(args) -> int:
    from evals.runner import RunOptions, run

    settings = load_settings()
    if args.max_usd is not None:
        settings = replace(settings, max_usd=args.max_usd)
    if args.rpm is not None:
        settings = replace(settings, rpm=args.rpm)
    provider = args.provider or settings.provider
    model = args.model or settings.model_for(provider)
    cases = load_cases()
    if args.category:
        cases = [c for c in cases if c.category in args.category]
    if args.case:
        missing = set(args.case) - {c.id for c in cases}
        if missing:
            raise SystemExit(f"unknown case id(s): {', '.join(sorted(missing))}")
        cases = [c for c in cases if c.id in args.case]

    print(f"{len(cases)} case(s), {provider}/{model}, {settings.rpm:g} requests/min, "
          f"budget ${settings.max_usd:.2f}, cache {'off' if args.no_cache else 'on'}")
    outcome = run(cases, settings, RunOptions(
        provider=provider, model=model, out_dir=args.out, cache_path=args.cache,
        recordings_path=args.recordings, read_cache=not args.no_cache, resume=args.resume,
    ))
    _print_summary(outcome.document["summary"])
    result = None
    if args.gate:
        result = gate_module.check(outcome.document, _load_baseline(args.baseline), settings.gate)
    _publish(outcome.run_dir, outcome.document, args.out, result)
    print(f"report: {outcome.run_dir / 'report.html'}")
    if outcome.stopped:
        print(f"STOPPED: {outcome.stopped}\nRun `python -m evals run --resume` later to finish.")
    if result is not None:
        _print_gate(result)
        return 0 if result.passed else 1
    return 0 if outcome.complete else 3


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "run":
        return _run(args)
    if args.command == "verify":
        from evals.verify import verify

        return verify(load_settings(), args.review)

    if args.command == "prove-gate":
        from evals.prove_gate import prove

        return prove(args.break_name, args.baseline, args.cache, args.recordings)

    settings = load_settings()
    if args.command == "compare":
        older = report.load(_find_report(args.older, args.out))
        newer = report.load(_find_report(args.newer, args.out))
        print(f"{older['meta']['run_id']} -> {newer['meta']['run_id']}")
        for key in ("overall_pct", "query_accuracy_pct", "cost_usd", "latency_p50_s", "latency_p95_s",
                    "input_tokens", "output_tokens"):
            print(f"  {key:20s} {older['summary'][key]:>12} -> {newer['summary'][key]}")
        result = gate_module.check(newer, older, settings.gate)
        _print_gate(result)
        return 0 if result.passed else 1

    path = _find_report(args.run, args.out)
    document = report.load(path)
    if args.command == "set-baseline":
        meta = document["meta"]
        if not meta.get("complete") or meta["cases_selected"] < sum(CATEGORIES.values()):
            print("not saved: a baseline must be a complete run of all cases", file=sys.stderr)
            return 1
        from evals.llm import ResponseCache

        cache = ResponseCache(args.cache, args.recordings)
        keys = [k for r in document["results"] for k in r.get("cache_keys", [])]
        saved = cache.export(keys, args.recordings)
        cache.close()
        slim = {"meta": meta, "results": [{k: r.get(k) for k in BASELINE_FIELDS} for r in document["results"]]}
        args.baseline.write_text(json.dumps(slim, indent=1) + "\n", encoding="utf-8")
        print(f"baseline is now {meta['run_id']} ({meta['model']}): {args.baseline}")
        print(f"recordings: {saved} entries in {args.recordings}")
        return 0

    result = gate_module.check(document, _load_baseline(args.baseline), settings.gate)
    _publish(path.parent, document, args.out, result if args.command == "gate" else None)
    print(f"report: {path.parent / 'report.html'}")
    if args.command == "gate":
        _print_gate(result)
        return 0 if result.passed else 1
    return 0
