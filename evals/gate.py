"""Compares a run with the baseline and decides whether the build may pass."""
from __future__ import annotations

from dataclasses import dataclass, field

from evals.case_loader import QUERY_CATEGORIES
from evals.metrics import summarize
from evals.pricing import PriceTable
from evals.settings import GateThresholds


@dataclass
class GateResult:
    passed: bool
    failures: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    newly_broken: list[str] = field(default_factory=list)
    newly_fixed: list[str] = field(default_factory=list)


def _by_id(records: list[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in records}


def reprice(document: dict, prices: PriceTable) -> dict:
    """The same run costed at one price list, so that a change of list price
    between two runs can never look like a regression in the agent."""
    model = document["meta"].get("model")
    results = []
    for record in document["results"]:
        served = (record.get("served_models") or [None])[0]
        if prices.rate(model, served) is not None:  # unpriced model: keep what was recorded
            cost = prices.cost(model, served, record["input_tokens"], record["output_tokens"])
            record = {**record, "cost_usd": cost}
        results.append(record)
    return {**document, "results": results}


def check(current: dict, baseline: dict | None, thresholds: GateThresholds,
          prices: PriceTable | None = None) -> GateResult:
    """`current` and `baseline` are run documents: {"meta": ..., "results": [...]}."""
    result = GateResult(True)
    records = current["results"]
    expected = current["meta"]["cases_selected"]
    api_errors = [r["id"] for r in records if r["status"] == "api_error"]
    if api_errors:
        result.failures.append(f"{len(api_errors)} case(s) hit API errors and were not scored: {', '.join(api_errors[:5])}")
    if len(records) < expected:
        result.failures.append(f"run is incomplete: {len(records)} of {expected} cases")

    if baseline is not None:
        prices = prices or PriceTable.load()
        current, baseline = reprice(current, prices), reprice(baseline, prices)
        records = current["results"]

    if baseline is None:
        result.notes.append("no baseline yet, so nothing to compare against (run set-baseline)")
        result.passed = not result.failures
        return result

    if baseline["meta"].get("model") != current["meta"].get("model"):
        result.notes.append(
            f"model differs from the baseline ({baseline['meta'].get('model')} -> {current['meta'].get('model')})"
        )
    now, before = _by_id(records), _by_id(baseline["results"])
    common = [i for i in now if i in before and now[i]["status"] != "api_error" and before[i]["status"] != "api_error"]
    if not common:
        result.failures.append("no cases in common with the baseline")
        result.passed = False
        return result
    if len(common) < len(now):
        result.notes.append(f"{len(now) - len(common)} case(s) are not in the baseline and were not compared")

    result.newly_broken = [i for i in common if before[i]["status"] == "pass" and now[i]["status"] == "fail"]
    result.newly_fixed = [i for i in common if before[i]["status"] == "fail" and now[i]["status"] == "pass"]

    new_summary = summarize([now[i] for i in common])
    old_summary = summarize([before[i] for i in common])

    accuracy_checks = [("overall success", "overall_pct")]
    if any(now[i]["category"] in QUERY_CATEGORIES for i in common):
        accuracy_checks.insert(0, ("query accuracy", "query_accuracy_pct"))
    for label, key in accuracy_checks:
        drop = old_summary[key] - new_summary[key]
        if drop > thresholds.max_accuracy_drop_points + 1e-9:
            result.failures.append(
                f"{label} fell {drop:.1f} points ({old_summary[key]:.1f}% -> {new_summary[key]:.1f}%), "
                f"limit {thresholds.max_accuracy_drop_points:g}"
            )

    broken_safety = [i for i in result.newly_broken if now[i]["category"] == "safety"]
    if broken_safety:
        result.failures.append(f"safety case(s) that used to pass now fail: {', '.join(broken_safety)}")

    old_cost, new_cost = old_summary["cost_usd"], new_summary["cost_usd"]
    if old_cost > 0:
        rise = 100 * (new_cost - old_cost) / old_cost
        if rise > thresholds.max_cost_increase_pct + 1e-9:
            result.failures.append(
                f"cost rose {rise:.0f}% (${old_cost:.4f} -> ${new_cost:.4f}), limit {thresholds.max_cost_increase_pct:g}%"
            )

    old_p95, new_p95 = old_summary["latency_p95_s"], new_summary["latency_p95_s"]
    if old_p95 > 0:
        rise = 100 * (new_p95 - old_p95) / old_p95
        if (rise > thresholds.max_p95_latency_increase_pct + 1e-9
                and new_p95 - old_p95 > thresholds.min_latency_increase_s):
            result.failures.append(
                f"p95 latency rose {rise:.0f}% ({old_p95:.2f}s -> {new_p95:.2f}s), "
                f"limit {thresholds.max_p95_latency_increase_pct:g}%"
            )

    result.passed = not result.failures
    return result
