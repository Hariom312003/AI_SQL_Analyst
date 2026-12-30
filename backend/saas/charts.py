"""Chart choice for the platform: pie, histogram and heatmap, on top of the
original agent's bar, line, scatter, single value and table."""
from __future__ import annotations

import math
import re

from backend.agents.visualization_agent import choose_chart

_SHARE = re.compile(r"\b(pie|share|proportion|percent|percentage|breakdown|split|composition)\b", re.I)
_DISTRIBUTION = re.compile(r"\b(histogram|distribution|frequency|spread)\b", re.I)
_TIME = ("date", "month", "year", "time", "day", "week", "quarter")
_MAX_SLICES, _MAX_HEAT_X, _MAX_HEAT_SERIES, _MAX_BINS = 8, 31, 15, 20


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _histogram(column: str, values: list[float]) -> dict:
    low, high = min(values), max(values)
    bins = 1 if low == high else min(_MAX_BINS, math.ceil(math.log2(len(values))) + 1)  # Sturges
    width = (high - low) / bins or 1
    counts = [0] * bins
    for value in values:
        counts[min(bins - 1, int((value - low) / width))] += 1
    edge = lambda i: f"{round(low + i * width, 2):,.10g}"  # noqa: E731
    return {"type": "histogram", "x": "range", "y": "count", "label": column,
            "data": [{"range": f"{edge(i)} to {edge(i + 1)}", "count": n} for i, n in enumerate(counts)]}


def choose(question: str, columns: list[str], rows: list[dict], truncated: bool = False) -> dict:
    if rows and columns:
        metric = columns[-1]
        numbers = [r[metric] for r in rows if _is_number(r.get(metric))]
        complete = len(numbers) == len(rows)

        wants_bins = _DISTRIBUTION.search(question) and (
            len(columns) == 1 or ("histogram" in question.lower() and _is_number(rows[0].get(columns[0]))))
        if wants_bins and len(numbers) >= 8:
            return _histogram(metric, numbers)

        if len(columns) == 3 and complete and not truncated:
            x, series = columns[0], columns[1]
            pairs = {(r[x], r[series]) for r in rows}
            across, down = {p[0] for p in pairs}, {p[1] for p in pairs}
            if (all(isinstance(v, str) for v in across | down) and len(pairs) == len(rows)
                    and 2 <= len(across) <= _MAX_HEAT_X and 2 <= len(down) <= _MAX_HEAT_SERIES):
                return {"type": "heatmap", "x": x, "series": series, "y": metric,
                        "data": [{x: r[x], series: r[series], metric: r[metric]} for r in rows]}

        if (len(columns) == 2 and complete and not truncated and _SHARE.search(question)
                and 2 <= len(rows) <= _MAX_SLICES and min(numbers) >= 0 and sum(numbers) > 0
                and not any(t in columns[0].lower() for t in _TIME)):
            return {"type": "pie", "x": columns[0], "y": metric,
                    "data": [{columns[0]: str(r[columns[0]]), metric: r[metric]} for r in rows]}
    return choose_chart(columns, rows)
