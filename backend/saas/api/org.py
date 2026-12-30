"""Organisation settings, team management, audit log and the platform admin view."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.saas.api.auth import clean_email
from backend.saas.api.common import owned
from backend.saas.db import (
    AuditLog, Dataset, Invitation, Membership, Organization, QueryRun, User, get_db,
)
from backend.saas.security import Principal, audit, digest, new_token, require, super_admin

router = APIRouter(tags=["organization"])
Role = Literal["admin", "manager", "analyst", "viewer"]


class OrgUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=120)
    currency: str | None = Field(None, pattern=r"^[A-Z]{3}$")


class Invite(BaseModel):
    email: str
    role: Role
    _email = field_validator("email")(clean_email)


class RoleChange(BaseModel):
    role: Role


@router.patch("/organization", status_code=204)
def update_org(body: OrgUpdate, who: Principal = Depends(require("admin")), db: Session = Depends(get_db)):
    org = db.get_one(Organization, who.org_id)
    org.name = body.name or org.name
    org.currency = body.currency or org.currency
    audit(db, who.org_id, who.user_id, "organization.updated")
    db.commit()


@router.get("/team")
def team(who: Principal = Depends(require("manager")), db: Session = Depends(get_db)):
    members = db.execute(select(Membership, User).join(User, User.id == Membership.user_id)
                         .where(Membership.org_id == who.org_id).order_by(Membership.created_at)).all()
    invites = db.scalars(select(Invitation).where(
        Invitation.org_id == who.org_id, Invitation.accepted_at.is_(None),
        Invitation.expires_at > datetime.now(timezone.utc))).all()
    return {"members": [{"id": m.id, "name": u.name, "email": u.email, "role": m.role} for m, u in members],
            "invitations": [{"id": i.id, "email": i.email, "role": i.role, "expires_at": i.expires_at}
                            for i in invites]}


@router.post("/team/invitations", status_code=201)
def invite(body: Invite, who: Principal = Depends(require("admin")), db: Session = Depends(get_db)):
    token = new_token()
    db.add(Invitation(org_id=who.org_id, email=body.email, role=body.role, token_hash=digest(token),
                      expires_at=datetime.now(timezone.utc) + timedelta(days=7)))
    audit(db, who.org_id, who.user_id, "invitation.created", f"{body.email} as {body.role}")
    db.commit()
    # No mail server is configured: the admin passes this one-time token on.
    return {"token": token, "expires_in_days": 7}


@router.delete("/team/invitations/{invite_id}", status_code=204)
def revoke(invite_id: uuid.UUID, who: Principal = Depends(require("admin")), db: Session = Depends(get_db)):
    db.delete(owned(db, Invitation, invite_id, who))
    db.commit()


def _keeps_an_admin(db: Session, membership: Membership) -> None:
    if membership.role != "admin":
        return
    admins = db.scalars(select(Membership.id).where(
        Membership.org_id == membership.org_id, Membership.role == "admin").with_for_update()).all()
    if len(admins) <= 1:
        raise HTTPException(409, "An organisation needs at least one admin.")


@router.patch("/team/members/{member_id}", status_code=204)
def change_role(member_id: uuid.UUID, body: RoleChange, who: Principal = Depends(require("admin")),
                db: Session = Depends(get_db)):
    member = owned(db, Membership, member_id, who)
    if body.role != "admin":
        _keeps_an_admin(db, member)
    member.role = body.role
    audit(db, who.org_id, who.user_id, "member.role_changed", f"{member.user_id} -> {body.role}")
    db.commit()


@router.delete("/team/members/{member_id}", status_code=204)
def remove(member_id: uuid.UUID, who: Principal = Depends(require("admin")), db: Session = Depends(get_db)):
    member = owned(db, Membership, member_id, who)
    _keeps_an_admin(db, member)
    audit(db, who.org_id, who.user_id, "member.removed", str(member.user_id))
    db.delete(member)
    db.commit()


@router.get("/audit")
def audit_log(limit: int = Query(100, ge=1, le=500), who: Principal = Depends(require("admin")),
              db: Session = Depends(get_db)):
    rows = db.execute(select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.user_id)
                      .where(AuditLog.org_id == who.org_id)
                      .order_by(AuditLog.created_at.desc()).limit(limit)).all()
    return [{"at": a.created_at, "user": email, "action": a.action, "detail": a.detail} for a, email in rows]


class Suspend(BaseModel):
    active: bool


@router.get("/admin/organizations")
def all_orgs(who: Principal = Depends(super_admin), db: Session = Depends(get_db)):
    """Counts only: a platform admin does not see any organisation's data."""
    def counts(model):
        return dict(db.execute(select(model.org_id, func.count()).group_by(model.org_id)).all())

    members, datasets, runs = counts(Membership), counts(Dataset), counts(QueryRun)
    return [{"id": o.id, "name": o.name, "plan": o.plan, "active": o.active, "created_at": o.created_at,
             "members": members.get(o.id, 0), "datasets": datasets.get(o.id, 0), "questions": runs.get(o.id, 0)}
            for o in db.scalars(select(Organization).order_by(Organization.created_at.desc()).limit(500))]


@router.patch("/admin/organizations/{org_id}", status_code=204)
def suspend(org_id: uuid.UUID, body: Suspend, who: Principal = Depends(super_admin), db: Session = Depends(get_db)):
    org = db.get(Organization, org_id)
    if not org:
        raise HTTPException(404, "Not found.")
    org.active = body.active
    audit(db, org_id, who.user_id, "organization.activated" if body.active else "organization.suspended")
    db.commit()
