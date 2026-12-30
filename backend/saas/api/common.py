from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.saas.security import Principal


def owned(db: Session, model, row_id: uuid.UUID, who: Principal):
    """Loads a row only if it belongs to the caller's organisation. A row of
    another organisation is reported as missing, so ids reveal nothing."""
    row = db.scalar(select(model).where(model.id == row_id, model.org_id == who.org_id))
    if row is None:
        raise HTTPException(404, "Not found.")
    return row
