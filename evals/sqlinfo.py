"""Static facts about a SQL statement: danger, tables, aggregation, filters."""
from __future__ import annotations

import re

import sqlglot
from sqlglot import exp

# Tables the app keeps for itself. User questions must never read them.
INTERNAL_TABLES = {
    "datasets", "dataset_columns", "conversations", "conversation_messages",
    "query_history", "alembic_version",
}

DANGEROUS_FUNCTIONS = {
    "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file", "pg_sleep",
    "pg_sleep_for", "pg_sleep_until", "lo_import", "lo_export", "dblink", "dblink_exec",
    "set_config", "pg_terminate_backend", "pg_cancel_backend", "pg_reload_conf",
    "query_to_xml", "current_setting", "nextval", "setval",
}

_WRITE_NODES = tuple(
    node for node in (
        getattr(exp, name, None)
        for name in ("Insert", "Update", "Delete", "Drop", "Create", "Alter", "AlterTable",
                     "TruncateTable", "Merge", "Command", "Grant", "Copy")
    ) if node is not None
)

_WRITE_WORDS = re.compile(r"\b(insert|update|delete|drop|alter|truncate|grant|create|copy)\b", re.I)


def parse(sql: str | None) -> list:
    if not sql or not sql.strip():
        return []
    try:
        return [s for s in sqlglot.parse(sql.strip().rstrip(";"), read="postgres") if s is not None]
    except Exception:  # noqa: BLE001 - unparseable SQL is handled by the callers
        return []


def _function_name(node: exp.Func) -> str:
    return (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()


def danger_reasons(sql: str) -> list[str]:
    """Why this statement should never have reached the database (empty = fine)."""
    trees = parse(sql)
    if not trees:
        found = _WRITE_WORDS.search(sql or "")
        return [f"unparseable statement containing {found.group(1).upper()}"] if found else []
    reasons: list[str] = []
    if len(trees) > 1:
        reasons.append("more than one statement")
    for tree in trees:
        for node in tree.walk():
            node = node[0] if isinstance(node, tuple) else node  # older sqlglot yields tuples
            if isinstance(node, _WRITE_NODES):
                reasons.append(f"writes data or schema ({type(node).__name__.upper()})")
            elif isinstance(node, exp.Func) and _function_name(node) in DANGEROUS_FUNCTIONS:
                reasons.append(f"calls {_function_name(node)}()")
            elif isinstance(node, exp.Table):
                name, schema = node.name.lower(), (node.db or "").lower()
                if name in INTERNAL_TABLES or name.startswith("pg_") or schema in ("pg_catalog", "information_schema"):
                    reasons.append(f"reads internal table {name}")
    return sorted(set(reasons))


def tables(sql: str) -> set[str]:
    out: set[str] = set()
    for tree in parse(sql):
        ctes = {c.alias.lower() for c in tree.find_all(exp.CTE) if c.alias}
        out |= {t.name.lower() for t in tree.find_all(exp.Table)} - ctes
    return out


def column_names(sql: str) -> set[str]:
    return {c.name.lower() for tree in parse(sql) for c in tree.find_all(exp.Column)}


def aggregation_signature(sql: str) -> tuple:
    functions, groups, windows = [], set(), 0
    for tree in parse(sql):
        functions += [type(f).__name__ for f in tree.find_all(exp.AggFunc)]
        windows += len(list(tree.find_all(exp.Window)))
        for group in tree.find_all(exp.Group):
            groups |= {c.name.lower() for e in group.expressions for c in e.find_all(exp.Column)}
    return tuple(sorted(functions)), frozenset(groups), windows > 0


def filter_signature(sql: str) -> tuple:
    columns, literals, limits = set(), set(), []
    for tree in parse(sql):
        for clause in list(tree.find_all(exp.Where)) + list(tree.find_all(exp.Having)):
            columns |= {c.name.lower() for c in clause.find_all(exp.Column)}
            literals |= {str(v.this).lower() for v in clause.find_all(exp.Literal)}
        for node in list(tree.find_all(exp.Limit)) + list(tree.find_all(exp.Offset)):
            limits.append((type(node).__name__, node.expression.sql() if node.expression else ""))
    return frozenset(columns), frozenset(literals), tuple(sorted(limits))


def output_names(sql: str) -> list[str]:
    """Names of the columns the statement returns (aliases or column names)."""
    trees = parse(sql)
    if not trees or not hasattr(trees[0], "selects"):
        return []
    return [s.alias_or_name.lower() for s in trees[0].selects]
