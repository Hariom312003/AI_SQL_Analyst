"""Data Analysis agent: deterministic statistics over the result rows, and a
check that every number in a written answer comes from them. No model is
involved, so nothing here can be invented."""
from __future__ import annotations

import re
import statistics
from datetime import date

_TIME_HINT = ("date", "month", "year", "week", "day", "quarter", "time", "period")
_FORECAST = re.compile(r"\b(predict|forecast|next (month|week|quarter|year)|projection)\b", re.I)
_NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")


def _numbers(rows: list[dict], column: str) -> list[float]:
    return [r[column] for r in rows if isinstance(r.get(column), (int, float)) and not isinstance(r.get(column), bool)]


def _linear_fit(values: list[float]) -> tuple[float, float]:
    xs = range(len(values))
    mx, my = (len(values) - 1) / 2, statistics.fmean(values)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, values)) / sum((x - mx) ** 2 for x in xs)
    return slope, my - slope * mx


def analyze(question: str, columns: list[str], rows: list[dict], truncated: bool = False) -> dict:
    out: dict = {"kpis": [], "insights": [], "recommendations": [], "anomalies": [], "forecast": None}
    if not rows or not columns:
        return out
    metric = next((c for c in reversed(columns)
                   if _numbers(rows, c) and not re.search(r"(^|_)(id|year|month)$", c)), None)
    if metric is None:
        return out
    values = _numbers(rows, metric)
    label = columns[0] if columns[0] != metric else None
    if len(values) > 1 and not truncated:
        out["kpis"] = [{"label": f"{name} {metric}", "value": round(v, 2)} for name, v in (
            ("Total", sum(values)), ("Average", statistics.fmean(values)),
            ("Highest", max(values)), ("Lowest", min(values)))]

    is_series = bool(label) and any(h in str(label).lower() for h in _TIME_HINT)
    if is_series and len(values) == len(rows) >= 2:
        ordered = sorted(rows, key=lambda r: str(r[label]))
        series = [r[metric] for r in ordered]
        previous, last = series[-2], series[-1]
        if previous:
            change = round((last - previous) / abs(previous) * 100, 1)
            direction = "rose" if change > 0 else "fell" if change < 0 else "did not change"
            out["insights"].append(f"{metric} {direction} {abs(change)}% from {ordered[-2][label]} to {ordered[-1][label]}.")
            if change < -10:
                out["recommendations"].append(f"Check what changed in {ordered[-1][label]}; a partial period can also cause a drop.")
        if _FORECAST.search(question) and len(series) >= 3:
            slope, start = _linear_fit(series)
            estimate = max(0.0, start + slope * len(series)) if min(series) >= 0 else start + slope * len(series)
            out["forecast"] = {"value": round(estimate, 2), "method": f"straight-line trend over {len(series)} periods"}
            out["insights"].append(
                f"A straight-line trend suggests {round(estimate, 2)} for the next period. "
                "This ignores seasonality; treat it as a rough guide.")
    elif label and len(values) == len(rows) >= 3 and min(values) >= 0 and sum(values) and not truncated:
        top = max(rows, key=lambda r: r[metric])
        share = round(top[metric] / sum(values) * 100, 1)
        out["insights"].append(f"{top[label]} is the largest, with {share}% of the {metric} shown.")
        if share >= 50:
            out["recommendations"].append(f"Over half depends on {top[label]}; consider how to reduce that risk.")

    if len(values) >= 8:  # robust z-score (median absolute deviation)
        median = statistics.median(values)
        mad = statistics.median(abs(v - median) for v in values)
        if mad:
            out["anomalies"] = [r for r in rows if isinstance(r.get(metric), (int, float))
                                and abs(0.6745 * (r[metric] - median) / mad) > 3.5][:20]
            if out["anomalies"]:
                out["insights"].append(f"{len(out['anomalies'])} unusual {metric} value(s) stand far from the typical {round(median, 2)}.")
    return out


def ungrounded_numbers(text: str, question: str, columns: list[str], rows: list[dict], analysis: dict) -> list[str]:
    """Numbers in `text` that match nothing the query or the analysis produced."""
    known: set[float] = {float(len(rows)), float(len(columns))}
    sources = [question, *analysis["insights"], *columns]
    for row in rows:
        for value in row.values():
            if isinstance(value, (int, float)):
                known.add(float(value))
            elif value is not None:
                sources.append(str(value))
    for column in columns:
        values = _numbers(rows, column)
        if values:
            known |= {sum(values), statistics.fmean(values), max(values), min(values)}
            if sum(values):
                known |= {v / sum(values) * 100 for v in values}
    known |= {float(k["value"]) for k in analysis["kpis"]}
    for source in sources:
        known |= {float(m.replace(",", "")) for m in _NUMBER.findall(str(source))}
    known |= {float(y) for y in range(date.today().year - 10, date.today().year + 2)}

    bad = []
    for match in _NUMBER.findall(text):
        value = float(match.replace(",", ""))
        decimals = len(match.split(".")[1]) if "." in match else 0
        tolerance = 0.5 * 10 ** -decimals + 1e-9
        small_count = decimals == 0 and 0 <= value <= 10  # "top 3", "2 reasons"
        if not small_count and not any(abs(abs(k) - abs(value)) <= tolerance for k in known):
            bad.append(match)
    return bad


def plain_summary(columns: list[str], rows: list[dict], analysis: dict) -> str:
    if not rows:
        return "The query ran and returned no matching rows."
    if len(rows) == 1:
        return "Result: " + ", ".join(f"{c} = {rows[0][c]}" for c in columns) + "."
    head = f"The query returned {len(rows)} rows; the first is " + ", ".join(f"{c} = {rows[0][c]}" for c in columns) + "."
    return " ".join([head, *analysis["insights"]])
