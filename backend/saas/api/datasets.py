"""Uploading, listing, previewing, replacing and deleting datasets."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.saas import datasets, ingest, tenancy
from backend.saas.api.common import owned
from backend.saas.config import get_settings
from backend.saas.db import Dataset, DatasetVersion, Organization, get_db
from backend.saas.security import Principal, audit, require

router = APIRouter(prefix="/datasets", tags=["datasets"])


def describe(db: Session, dataset: Dataset, full: bool = False) -> dict:
    versions = db.scalars(select(DatasetVersion).where(
        DatasetVersion.org_id == dataset.org_id, DatasetVersion.dataset_id == dataset.id)
        .order_by(DatasetVersion.version.desc())).all()
    latest = versions[0] if versions else None
    current = next((v for v in versions if v.version == dataset.current_version), None)
    shown = current or latest
    out = {
        "id": dataset.id, "name": dataset.name, "table_name": dataset.table_name,
        "current_version": dataset.current_version, "created_at": dataset.created_at,
        "status": latest.status if latest else "failed", "progress": latest.progress if latest else 0,
        "error": latest.error if latest else None,
        "row_count": current.row_count if current else 0,
        "health_score": (current.summary or {}).get("health_score") if current else None,
    }
    if full and shown:
        out["columns"] = shown.columns or []
        out["summary"] = shown.summary or {}
        out["versions"] = [{"version": v.version, "status": v.status, "rows": v.row_count,
                            "filename": v.filename, "created_at": v.created_at} for v in versions]
    return out


@router.get("")
def list_datasets(who: Principal = Depends(require("viewer")), db: Session = Depends(get_db)):
    rows = db.scalars(select(Dataset).where(Dataset.org_id == who.org_id).order_by(Dataset.created_at.desc()))
    return [describe(db, d) for d in rows]


@router.post("", status_code=202)
def upload(file: UploadFile = File(...), name: str | None = Form(None, max_length=120),
           dataset_id: uuid.UUID | None = Form(None),
           who: Principal = Depends(require("manager")), db: Session = Depends(get_db)):
    """Queues a new dataset, or a new version of `dataset_id`."""
    settings = get_settings()
    filename = (file.filename or "upload.csv").replace("\\", "/").rsplit("/", 1)[-1][:255]
    if not filename.lower().endswith((".csv", ".tsv", ".txt")):
        raise HTTPException(400, "Upload a .csv, .tsv or .txt file.")
    # Serialise uploads per organisation so names, versions and quotas cannot race.
    db.get(Organization, who.org_id, with_for_update=True)
    if dataset_id:
        dataset = owned(db, Dataset, dataset_id, who)
    else:
        count = db.scalar(select(func.count()).select_from(Dataset).where(Dataset.org_id == who.org_id))
        if (count or 0) >= settings.max_datasets_per_org:
            raise HTTPException(409, f"Your plan allows {settings.max_datasets_per_org} datasets.")
        display = (name or filename.rsplit(".", 1)[0]).strip()[:120] or "dataset"
        taken = set(db.scalars(select(Dataset.table_name).where(Dataset.org_id == who.org_id)))
        base = table = ingest.identifier(display, "dataset")
        n = 1
        while table in taken:
            n += 1
            table = f"{base}_{n}"
        dataset = Dataset(id=uuid.uuid4(), org_id=who.org_id, name=display, table_name=table)
        db.add(dataset)
        db.flush()
    version_number = 1 + (db.scalar(select(func.max(DatasetVersion.version))
                                    .where(DatasetVersion.dataset_id == dataset.id)) or 0)
    version_id = uuid.uuid4()
    path = datasets.upload_path(who.org_id, version_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    size, limit = 0, settings.max_upload_mb * 1024 * 1024
    try:
        with path.open("wb") as out:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"The file is larger than {settings.max_upload_mb} MB.")
                out.write(chunk)
        if not size:
            raise HTTPException(400, "The file is empty.")
        db.add(DatasetVersion(id=version_id, org_id=who.org_id, dataset_id=dataset.id, version=version_number,
                              filename=filename, size_bytes=size))
        audit(db, who.org_id, who.user_id, "dataset.uploaded", f"{dataset.name} v{version_number}")
        db.commit()
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if settings.jobs_inline:
        datasets.process(version_id)
        db.expire_all()
    return describe(db, dataset)


@router.get("/{dataset_id}")
def get_dataset(dataset_id: uuid.UUID, who: Principal = Depends(require("viewer")), db: Session = Depends(get_db)):
    return describe(db, owned(db, Dataset, dataset_id, who), full=True)


@router.get("/{dataset_id}/preview")
def preview(dataset_id: uuid.UUID, page: int = Query(1, ge=1, le=10_000), size: int = Query(25, ge=1, le=100),
            who: Principal = Depends(require("viewer")), db: Session = Depends(get_db)):
    dataset = owned(db, Dataset, dataset_id, who)
    if not dataset.current_version:
        raise HTTPException(409, "This dataset is not ready yet.")
    columns, rows, more = tenancy.run_query(
        who.org_id, f"SELECT * FROM {dataset.table_name} OFFSET {(page - 1) * size}", row_limit=size)
    return {"columns": columns, "rows": [dict(zip(columns, r)) for r in rows], "has_more": more}


class ColumnUpdate(BaseModel):
    description: str = Field(max_length=300)


@router.patch("/{dataset_id}/columns/{column}", status_code=204)
def describe_column(dataset_id: uuid.UUID, column: str, body: ColumnUpdate,
                    who: Principal = Depends(require("manager")), db: Session = Depends(get_db)):
    version = datasets.current_version(db, owned(db, Dataset, dataset_id, who))
    if not version:
        raise HTTPException(409, "This dataset is not ready yet.")
    columns = [dict(c) for c in version.columns or []]
    target = next((c for c in columns if c["name"] == column), None)
    if not target:
        raise HTTPException(404, "Column not found.")
    target["description"] = body.description
    version.columns = columns
    db.commit()


@router.delete("/{dataset_id}", status_code=204)
def delete(dataset_id: uuid.UUID, who: Principal = Depends(require("manager")), db: Session = Depends(get_db)):
    dataset = owned(db, Dataset, dataset_id, who)
    versions = list(db.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id == dataset.id)).all())
    audit(db, who.org_id, who.user_id, "dataset.deleted", dataset.name)
    db.delete(dataset)  # versions, conversations and their answers cascade
    db.commit()
    datasets.drop_tables(dataset, versions)
