"""Validator Agent -- syntax check, read-only enforcement, and hallucinated
table/column detection using sqlglot against the live Postgres schema."""
from __future__ import annotations

import re

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from backend.agents.instrumentation import instrumented
from backend.agents.state import AgentState
from backend.database.schema_catalog import get_known_tables


# Functions that reach past the uploaded tables: server files, other databases,
# server settings, or a query passed in as text.
_BLOCKED_FUNCTIONS = re.compile(
    r"^(pg_|lo_|dblink|set_config|current_setting|(query|table|schema|database|cursor)_to_xml)", re.I
)


# Statements that write or lock. PostgreSQL accepts some of them inside WITH,
# below an outer SELECT, so the whole tree has to be searched.
_WRITES = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter,
           exp.TruncateTable, exp.Command, exp.Into, exp.Lock)
_READ_ONLY = "Only SELECT statements are permitted (read-only enforcement)."


def validate_sql(sql: str, known_tables: dict[str, set[str]]) -> list[str]:
    sql_clean = sql.strip().rstrip(";")

    try:
        statements = sqlglot.parse(sql_clean, read="postgres")
    except Exception as exc:  # noqa: BLE001
        return [f"SQL failed to parse: {exc}"]

    if len(statements) != 1 or statements[0] is None:
        return ["Only a single SQL statement is allowed."]

    tree = statements[0]

    if not isinstance(tree, (exp.Select, exp.SetOperation)) or tree.find(*_WRITES):
        return [_READ_ONLY]

    errors: list[str] = []
    cte_names = {cte.alias.lower() for cte in tree.find_all(exp.CTE) if cte.alias}
    referenced_tables = {t.name.lower() for t in tree.find_all(exp.Table)} - cte_names
    # A CTE can borrow a real table's name and so hide it from the line above;
    # scope analysis says what each FROM really reads.
    try:
        referenced_tables |= {
            source.name.lower()
            for scope in traverse_scope(tree)
            for _, source in scope.selected_sources.values()
            if isinstance(source, exp.Table)
        }
    except Exception as exc:  # noqa: BLE001 - if it can't be analysed, don't run it
        return [f"SQL could not be analysed: {exc}"]
    unknown_tables = referenced_tables - set(known_tables)
    if unknown_tables:
        errors.append(f"Unknown table(s) referenced: {', '.join(sorted(unknown_tables))}.")
    blocked = sorted({f.name for f in tree.find_all(exp.Anonymous) if _BLOCKED_FUNCTIONS.match(f.name)})
    if blocked:
        errors.append(f"Function(s) not allowed: {', '.join(blocked)}.")

    # Best-effort column-level check, skipped for CTEs (a CTE can introduce
    # computed/renamed columns that won't match the physical schema).
    if not unknown_tables and not cte_names:
        # aliases defined anywhere, subqueries included
        aliases = {a.alias.lower() for a in tree.find_all(exp.Alias) if a.alias}
        all_known_columns = {col for cols in known_tables.values() for col in cols}
        for col_expr in tree.find_all(exp.Column):
            col_name = col_expr.name.lower()
            if col_name in ("", "*") or col_name in aliases:
                continue
            if col_name not in all_known_columns:
                errors.append(f"Unknown column referenced: '{col_name}'.")

    return errors


@instrumented("validator_agent")
def run(state: AgentState) -> AgentState:
    known_tables = get_known_tables()
    errors = validate_sql(state["sql"], known_tables)
    state["is_valid"] = not errors
    state["validation_errors"] = errors
    return state
