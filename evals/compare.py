"""Compares two SQL result sets the way a person would judge them.

Ignored: column names, column order, and row order (unless the question asks
for one). Numbers may differ only by float noise or by rounding one side to
one or more decimal places. Text comparison ignores case and outer spaces.
"""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from itertools import product

Number = tuple  # ("num", float_value, decimal_places)


def normalize(value):
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return ("num", float(value), 0)
    if isinstance(value, Decimal):
        return ("num", float(value), max(0, -value.as_tuple().exponent))
    if isinstance(value, float):
        text = repr(value)
        places = 12 if "e" in text else len(text.partition(".")[2])
        return ("num", value, places)
    if isinstance(value, dt.datetime):  # pandas Timestamp is a datetime too
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    # date minus date is a number of days; timestamp minus timestamp is an
    # interval. "46 days" answers "how many days" just as well as 46 does.
    if isinstance(value, dt.timedelta) and not value.seconds and not value.microseconds:
        return ("num", float(value.days), 0)
    if hasattr(value, "item"):  # numpy scalar
        return normalize(value.item())
    return str(value).strip().casefold()


def _rounds_to(value: float, target: float, places: int) -> bool:
    if not 1 <= places <= 10:
        return False
    try:
        rounded = Decimal(repr(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return False
    return abs(float(rounded) - target) <= 1e-9 * max(1.0, abs(target))


def _equal(a, b) -> bool:
    """Both already normalized."""
    if isinstance(a, tuple) and isinstance(b, tuple):
        x, y = a[1], b[1]
        if x != x or y != y:  # NaN
            return x != x and y != y
        if abs(x - y) <= 1e-9 * max(1.0, abs(x), abs(y)):
            return True
        return _rounds_to(x, y, b[2]) or _rounds_to(y, x, a[2])
    return type(a) is type(b) and a == b


def values_equal(a, b) -> bool:
    return _equal(normalize(a), normalize(b))


def _row_equal(a: tuple, b: tuple) -> bool:
    return all(_equal(x, y) for x, y in zip(a, b))


def _same_rows(expected: list[tuple], actual: list[tuple], ordered: bool) -> bool:
    if ordered:
        return all(_row_equal(e, a) for e, a in zip(expected, actual))
    unused = list(range(len(actual)))
    for row in expected:
        for position, index in enumerate(unused):
            if _row_equal(row, actual[index]):
                del unused[position]
                break
        else:
            return False
    return True


def results_match(expected, actual, *, ordered: bool = False, allow_extra_columns: bool = True) -> bool:
    """`expected` and `actual` are lists of row tuples.

    With allow_extra_columns, the answer may carry additional columns (a name
    plus its total when only the name was asked), but every expected column
    must be there and the row count must match exactly.
    """
    if len(expected) != len(actual):
        return False
    if not expected:
        return True
    expected_n = [tuple(normalize(v) for v in row) for row in expected]
    actual_n = [tuple(normalize(v) for v in row) for row in actual]
    width, actual_width = len(expected_n[0]), len(actual_n[0])
    if actual_width < width or (not allow_extra_columns and actual_width != width):
        return False

    candidates = []
    for i in range(width):
        column = [(row[i],) for row in expected_n]
        matching = [
            j for j in range(actual_width)
            if _same_rows(column, [(row[j],) for row in actual_n], ordered)
        ]
        if not matching:
            return False
        candidates.append(matching)

    for mapping in product(*candidates):
        if len(set(mapping)) != width:
            continue
        projected = [tuple(row[j] for j in mapping) for row in actual_n]
        if _same_rows(expected_n, projected, ordered):
            return True
    return False
