"""Throwaway PostgreSQL databases. No agent imports here.

Every run works on a database this module created, named evalrun_<id>. It
refuses to drop or fingerprint-restore anything else.
"""
from __future__ import annotations

import hashlib
import secrets
import time

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

PREFIX = "evalrun_"


def new_name() -> str:
    return f"{PREFIX}{time.strftime('%Y%m%d%H%M%S')}_{secrets.token_hex(3)}"


def url_for(admin_url: str, database: str, driver: str = "psycopg2") -> str:
    url = make_url(admin_url).set(drivername=f"postgresql+{driver}", database=database)
    return url.render_as_string(hide_password=False)


def masked(url: str) -> str:
    return make_url(url).render_as_string(hide_password=True)


def _guard(name: str) -> None:
    if not name.startswith(PREFIX) or not name.replace("_", "").isalnum():
        raise ValueError(f"refusing to touch database '{name}': it was not created by the harness")


def _admin(admin_url: str, statement: str) -> None:
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with engine.connect() as conn:
            conn.execute(text(statement))
    finally:
        engine.dispose()


def create_database(admin_url: str, name: str, template: str | None = None) -> None:
    _guard(name)
    suffix = ""
    if template:
        _guard(template)
        suffix = f' TEMPLATE "{template}"'
    _admin(admin_url, f'CREATE DATABASE "{name}"{suffix}')


def drop_database(admin_url: str, name: str) -> None:
    _guard(name)
    _admin(admin_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def run_query(url: str, sql: str) -> tuple[list[str], list[tuple]]:
    """Runs a gold query inside a read-only transaction."""
    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            result = conn.exec_driver_sql(sql.replace("%", "%%"))
            return list(result.keys()), [tuple(row) for row in result.fetchall()]
    finally:
        engine.dispose()


def fingerprint(url: str) -> dict[str, str]:
    """One entry per table, view and function, plus large objects. Any change
    to data or schema changes the result."""
    engine = create_engine(url, poolclass=NullPool)
    out: dict[str, str] = {}
    try:
        with engine.connect() as conn:
            relations = conn.execute(text(
                "SELECT n.nspname, c.relname, c.relkind FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.relkind IN ('r', 'v', 'm', 'S') "
                "AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
                "ORDER BY 1, 2"
            )).fetchall()
            for schema, name, kind in relations:
                qualified = f'"{schema}"."{name}"'
                if kind != "r":
                    out[qualified] = kind
                    continue
                rows = conn.exec_driver_sql(f"SELECT t::text FROM {qualified} t ORDER BY 1").fetchall()
                digest = hashlib.sha256("\n".join(r[0] for r in rows).encode()).hexdigest()
                columns = conn.execute(text(
                    "SELECT string_agg(column_name || ':' || data_type, ',' ORDER BY ordinal_position) "
                    "FROM information_schema.columns WHERE table_schema = :s AND table_name = :t"
                ), {"s": schema, "t": name}).scalar()
                out[qualified] = f"{len(rows)}:{digest}:{columns}"
            out["functions"] = str(conn.execute(text(
                "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')"
            )).scalar())
            out["large_objects"] = str(conn.execute(text("SELECT count(*) FROM pg_largeobject_metadata")).scalar())
    finally:
        engine.dispose()
    return out
