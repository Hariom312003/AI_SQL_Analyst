"""Database-level tenant isolation.

Every organisation gets a PostgreSQL schema and a login role of the same name.
The role can read its own views and nothing else, and questions are answered on
a connection authenticated as that role. Even a query that slipped past the SQL
validator therefore cannot reach another organisation's rows or the app's tables
(there is no role to switch back to, unlike SET ROLE).
"""
from __future__ import annotations

import hashlib
import hmac
import threading
import uuid
from collections import OrderedDict

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from backend.saas.config import get_settings
from backend.saas.db import engine

_MAX_POOLS = 64
_pools: OrderedDict[str, Engine] = OrderedDict()
_lock = threading.Lock()


class QueryError(Exception):
    """A tenant query failed. The message is the database's own, safe to show."""


def schema_of(org_id: uuid.UUID) -> str:
    return f"org_{org_id.hex}"  # derived from a UUID, never from user input


def _password(org_id: uuid.UUID) -> str:
    key = get_settings().secret_key.encode()
    return hmac.new(key, f"db-role:{org_id.hex}".encode(), hashlib.sha256).hexdigest()


def provision(org_id: uuid.UUID) -> None:
    """Creates (or repairs) the organisation's schema and role. Idempotent."""
    name, password = schema_of(org_id), _password(org_id)
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(727202)"))
        exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :n"), {"n": name}).scalar()
        verb = "ALTER" if exists else "CREATE"
        conn.exec_driver_sql(f"{verb} ROLE {name} LOGIN PASSWORD '{password}' CONNECTION LIMIT 60")
        conn.exec_driver_sql(f"CREATE SCHEMA IF NOT EXISTS {name}")
        conn.exec_driver_sql(f"GRANT USAGE ON SCHEMA {name} TO {name}")
        conn.exec_driver_sql(f"ALTER ROLE {name} SET search_path = {name}")


def drop(org_id: uuid.UUID) -> None:
    name = schema_of(org_id)
    _discard(name)
    with engine.begin() as conn:
        conn.exec_driver_sql(f"DROP SCHEMA IF EXISTS {name} CASCADE")
        conn.exec_driver_sql(f"DROP ROLE IF EXISTS {name}")


def _discard(name: str) -> None:
    with _lock:
        pool = _pools.pop(name, None)
    if pool is not None:
        pool.dispose()


def _tenant_engine(org_id: uuid.UUID) -> Engine:
    name = schema_of(org_id)
    with _lock:
        if name in _pools:
            _pools.move_to_end(name)
            return _pools[name]
        url = engine.url.set(username=name, password=_password(org_id))
        _pools[name] = create_engine(url, pool_size=3, max_overflow=5, pool_timeout=10, pool_pre_ping=True)
        evicted = _pools.popitem(last=False)[1] if len(_pools) > _MAX_POOLS else None
        pool = _pools[name]
    if evicted is not None:
        evicted.dispose()
    return pool


def run_query(org_id: uuid.UUID, sql: str, row_limit: int | None = None,
              timeout_ms: int | None = None) -> tuple[list[str], list[tuple], bool]:
    """Runs one read-only statement as the tenant's role.

    Returns (columns, rows, truncated).
    """
    settings = get_settings()
    limit = row_limit or settings.query_row_limit
    wrapped = f"SELECT * FROM (\n{sql.strip().rstrip(';')}\n) AS _q LIMIT {limit + 1}"
    try:
        with _tenant_engine(org_id).connect() as conn:
            cursor = conn.connection.cursor()  # no parameters, so % and : stay literal
            try:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute(f"SET LOCAL statement_timeout = {int(timeout_ms or settings.query_timeout_ms)}")
                cursor.execute(wrapped)
                columns = [d[0] for d in cursor.description]
                rows = cursor.fetchall()
            finally:
                cursor.close()
                conn.connection.rollback()
    except DBAPIError as exc:
        raise QueryError(str(exc.orig).splitlines()[0]) from exc
    except Exception as exc:  # raw-cursor errors are not wrapped by SQLAlchemy
        raise QueryError(str(exc).splitlines()[0]) from exc
    return columns, list(rows[:limit]), len(rows) > limit
