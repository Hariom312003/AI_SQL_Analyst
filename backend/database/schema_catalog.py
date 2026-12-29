"""Reflects the *actual* live Postgres schema (not just our own metadata
records) so the SQL Validator Agent can catch hallucinated tables/columns
against ground truth."""
from __future__ import annotations

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from backend.database.models import Dataset
from backend.database.postgres import sync_engine


def get_known_tables() -> dict[str, set[str]]:
    """What a question may read: the uploaded datasets, never the app's own
    tables (chat messages, query history)."""
    inspector = inspect(sync_engine)
    with Session(sync_engine) as session:
        uploaded = set(session.scalars(select(Dataset.table_name)))
    return {
        name.lower(): {col["name"].lower() for col in inspector.get_columns(name)}
        for name in inspector.get_table_names()
        if name in uploaded
    }
