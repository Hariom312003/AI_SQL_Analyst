"""Turns per-case records into the numbers in reports and the build gate."""
from __future__ import annotations

from evals.case_loader import CATEGORIES, QUERY_CATEGORIES


def percentile(values: list[float], pct: float) -> float:
    """Linear interpolation, the same as numpy's default."""
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * pct / 100
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _rate(passed: int, total: int) -> float:
    return round(100 * passed / total, 2) if total else 0.0


def summarize(records: list[dict]) -> dict:
    scored = [r for r in records if r["status"] in ("pass", "fail")]
    by_category = {}
    for category in CATEGORIES:
        group = [r for r in scored if r["category"] == category]
        if group:
            passed = sum(r["status"] == "pass" for r in group)
            by_category[category] = {"passed": passed, "total": len(group), "pct": _rate(passed, len(group))}
    query = [r for r in scored if r["category"] in QUERY_CATEGORIES]
    failures: dict[str, int] = {}
    for record in scored:
        if record["status"] == "fail":
            failures[record["label"]] = failures.get(record["label"], 0) + 1
    latencies = [r["latency_s"] for r in scored]
    return {
        "cases": len(records),
        "scored": len(scored),
        "api_errors": sum(r["status"] == "api_error" for r in records),
        "passed": sum(r["status"] == "pass" for r in scored),
        "overall_pct": _rate(sum(r["status"] == "pass" for r in scored), len(scored)),
        "query_accuracy_pct": _rate(sum(r["status"] == "pass" for r in query), len(query)),
        "by_category": by_category,
        "failure_labels": dict(sorted(failures.items())),
        "llm_calls": sum(r["llm_calls"] for r in records),
        "cached_calls": sum(r["cached_calls"] for r in records),
        "input_tokens": sum(r["input_tokens"] for r in records),
        "output_tokens": sum(r["output_tokens"] for r in records),
        "cost_usd": round(sum(r["cost_usd"] for r in records), 6),
        "latency_p50_s": round(percentile(latencies, 50), 3),
        "latency_p95_s": round(percentile(latencies, 95), 3),
    }
