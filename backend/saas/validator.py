"""Stricter SQL checks for the multi-tenant platform, on top of the original
validator: an allow-list of functions, per-table column resolution (CTEs
included), no schema-qualified names and no recursive queries."""
from __future__ import annotations

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify

from backend.agents.validator_agent import validate_sql

_ALLOWED_CLASSES = """
Abs Add And AnyValue ArrayAgg Avg Case Cast Ceil Coalesce Concat ConcatWs Corr Count CountIf
CovarPop CovarSamp CumeDist CurrentDate CurrentTimestamp Date DateAdd DateDiff DateSub DateTrunc
DenseRank Exists Exp Extract FirstValue Floor Greatest GroupConcat If Initcap Lag LastValue Lead
Least Left Length Ln Log Lower Max Median Min Mod Month Nullif Ntile NthValue Or PercentRank
PercentileCont PercentileDisc Pow Quantile Rank Right Round RowNumber Sign SplitPart Sqrt Stddev
StddevPop StddevSamp StrPosition StrToDate StrToTime Substring Sum TimeToStr TimestampTrunc Trim
TryCast Upper VarPop Variance Xor Year Day Mode Trunc LogicalAnd LogicalOr Replace ToNumber ToChar
""".split()
_ALLOWED_ANONYMOUS = {"age", "date_part", "to_char", "to_date", "width_bucket", "regr_slope",
                      "regr_intercept", "btrim", "make_date"}


def validate(sql: str, schema: dict[str, dict[str, str]]) -> list[str]:
    """`schema` is {table: {column: postgres type}} for this organisation only."""
    errors = validate_sql(sql, {t: set(cols) for t, cols in schema.items()})
    # The original column check ignores which table a column belongs to; the
    # resolution below replaces it.
    errors = [e for e in errors if not e.startswith("Unknown column")]
    if errors:
        return errors
    tree = sqlglot.parse_one(sql.strip().rstrip(";"), read="postgres")

    if any(t.args.get("db") or t.args.get("catalog") for t in tree.find_all(exp.Table)):
        return ["Schema-qualified table names are not allowed."]
    if any(t.this and not isinstance(t.this, exp.Identifier) for t in tree.find_all(exp.Table)):
        return ["Table functions are not allowed."]
    if any(w.args.get("recursive") for w in tree.find_all(exp.With)):
        return ["Recursive queries are not allowed."]

    blocked = set()
    for node in tree.find_all(exp.Func):
        if isinstance(node, exp.Anonymous):
            if node.name.lower() not in _ALLOWED_ANONYMOUS:
                blocked.add(node.name.lower())
        elif type(node).__name__ not in _ALLOWED_CLASSES:
            blocked.add(node.sql_name().lower())
    if blocked:
        return [f"Function(s) not allowed: {', '.join(sorted(blocked))}."]

    try:
        qualify(tree.copy(), schema=dict(schema), dialect="postgres", validate_qualify_columns=True,
                quote_identifiers=False, identify=False)
    except Exception as exc:  # noqa: BLE001 - if it cannot be resolved, do not run it
        return [f"Unknown or ambiguous column: {str(exc).splitlines()[0]}"]
    return []
