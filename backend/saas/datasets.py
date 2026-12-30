"""Dataset lifecycle: what exists, which version is current, and the job queue."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from loguru import logger
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from backend.saas import ingest
from backend.saas.config import get_settings
from backend.saas.db import Dataset, DatasetVersion, SessionLocal, engine
from backend.saas.tenancy import schema_of

_STALE = timedelta(minutes=10)
_MAX_ATTEMPTS = 3


def physical_table(dataset: Dataset, version: int) -> str:
    return f"{dataset.table_name}__v{version}"


def upload_path(org_id: uuid.UUID, version_id: uuid.UUID) -> Path:
    return Path(get_settings().upload_dir) / org_id.hex / f"{version_id.hex}.csv"


def current_version(db: Session, dataset: Dataset) -> DatasetVersion | None:
    return db.scalar(select(DatasetVersion).where(
        DatasetVersion.org_id == dataset.org_id, DatasetVersion.dataset_id == dataset.id,
        DatasetVersion.version == dataset.current_version))


def point_view(org_id: uuid.UUID, view: str, table: str) -> None:
    """Atomically makes `view` (the name used in SQL) show one version's table."""
    schema = schema_of(org_id)
    with engine.begin() as conn:
        conn.exec_driver_sql(f"DROP VIEW IF EXISTS {schema}.{view}")
        conn.exec_driver_sql(f"CREATE VIEW {schema}.{view} AS SELECT * FROM {schema}.{table}")
        conn.exec_driver_sql(f"GRANT SELECT ON {schema}.{view} TO {schema}")


def drop_tables(dataset: Dataset, versions: list[DatasetVersion]) -> None:
    schema = schema_of(dataset.org_id)
    with engine.begin() as conn:
        conn.exec_driver_sql(f"DROP VIEW IF EXISTS {schema}.{dataset.table_name}")
        for v in versions:
            conn.exec_driver_sql(f"DROP TABLE IF EXISTS {schema}.{physical_table(dataset, v.version)}")
    for v in versions:
        upload_path(dataset.org_id, v.id).unlink(missing_ok=True)


def claim_job() -> uuid.UUID | None:
    """Takes one queued (or abandoned) version. Safe with any number of workers."""
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        job = db.scalar(
            select(DatasetVersion)
            .where(or_(DatasetVersion.status == "queued",
                       (DatasetVersion.status == "processing") & (DatasetVersion.heartbeat_at < now - _STALE)))
            .order_by(DatasetVersion.created_at).limit(1).with_for_update(skip_locked=True))
        if job is None:
            return None
        job.attempts += 1
        if job.attempts > _MAX_ATTEMPTS:
            job.status, job.error = "failed", "Processing was interrupted repeatedly."
            return None
        job.status, job.heartbeat_at = "processing", now
        return job.id


def _progress(version_id: uuid.UUID):
    def report(percent: int) -> None:
        with SessionLocal.begin() as db:
            db.execute(update(DatasetVersion).where(DatasetVersion.id == version_id)
                       .values(progress=percent, heartbeat_at=func.now()))
    return report


def process(version_id: uuid.UUID) -> None:
    settings = get_settings()
    with SessionLocal() as db:
        version = db.get(DatasetVersion, version_id)
        dataset = db.get(Dataset, version.dataset_id) if version else None
    if version is None or dataset is None:
        return  # deleted while queued
    path = upload_path(version.org_id, version.id)
    table = physical_table(dataset, version.version)
    try:
        result = ingest.load(path, version.org_id, table, settings.max_rows, settings.max_columns,
                             _progress(version_id))
        with SessionLocal.begin() as db:
            live = db.get(Dataset, dataset.id, with_for_update=True)
            row = db.get(DatasetVersion, version_id)
            if live is None or row is None:  # deleted while loading
                with engine.begin() as conn:
                    conn.exec_driver_sql(f"DROP TABLE IF EXISTS {schema_of(version.org_id)}.{table}")
                return
            row.status, row.progress, row.error = "ready", 100, None
            row.row_count, row.columns, row.summary = result["row_count"], result["columns"], result["summary"]
            if version.version > live.current_version:
                point_view(live.org_id, live.table_name, table)
                live.current_version = version.version
    except Exception as exc:  # noqa: BLE001 - a bad file must not stop the worker
        message = str(exc) if isinstance(exc, ingest.IngestError) else "The file could not be processed."
        logger.exception("Ingestion of version {} failed", version_id)
        with SessionLocal.begin() as db:
            db.execute(update(DatasetVersion).where(DatasetVersion.id == version_id)
                       .values(status="failed", error=message[:500]))
    finally:
        path.unlink(missing_ok=True)  # the rows are in PostgreSQL; do not keep a raw copy
