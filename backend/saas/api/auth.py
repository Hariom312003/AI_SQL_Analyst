"""Registration, sign-in, token rotation and invitations."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.saas import mail, tenancy
from backend.saas.config import get_settings
from backend.saas.db import (
    Invitation, Membership, Organization, PasswordReset, RefreshToken, User, get_db,
)
from backend.saas.security import (
    Principal, access_token, audit, check_password, digest, hash_password, new_token,
    principal, rate_limit,
)

router = APIRouter(prefix="/auth", tags=["auth"])
COOKIE = "refresh_token"
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def clean_email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 254 or not _EMAIL.match(value):
        raise ValueError("Enter a valid email address.")
    return value


class Credentials(BaseModel):
    email: str
    password: str = Field(min_length=1, max_length=128)
    _email = field_validator("email")(clean_email)


class Register(Credentials):
    password: str = Field(min_length=10, max_length=128)
    name: str = Field(min_length=1, max_length=120)
    organization: str = Field(min_length=2, max_length=120)


class Login(Credentials):
    organization_id: uuid.UUID | None = None


class Accept(BaseModel):
    token: str
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=10, max_length=128)


def _limit(request: Request) -> None:
    rate_limit(f"auth:{request.client.host if request.client else '?'}", get_settings().auth_rate_limit_per_minute)


def _session(db: Session, response: Response, user: User, org_id: uuid.UUID, family: uuid.UUID | None = None) -> dict:
    settings = get_settings()
    token = new_token()
    db.add(RefreshToken(user_id=user.id, org_id=org_id, family=family or uuid.uuid4(), token_hash=digest(token),
                        expires_at=datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_days)))
    db.commit()
    response.set_cookie(COOKIE, token, httponly=True, secure=settings.cookie_secure, samesite="strict",
                        max_age=settings.refresh_token_days * 86400, path="/api/v1/auth")
    return {"access_token": access_token(user.id, org_id), "token_type": "bearer"}


@router.post("/register", status_code=201)
def register(body: Register, request: Request, response: Response, db: Session = Depends(get_db)):
    _limit(request)
    if not get_settings().allow_registration:
        raise HTTPException(403, "Registration is closed. Ask an admin for an invitation.")
    if db.scalar(select(User.id).where(User.email == body.email)):
        raise HTTPException(409, "An account with this email already exists.")
    user = User(id=uuid.uuid4(), email=body.email, name=body.name.strip(),
                password_hash=hash_password(body.password))
    org = Organization(id=uuid.uuid4(), name=body.organization.strip())
    db.add_all([user, org])
    db.flush()
    db.add(Membership(org_id=org.id, user_id=user.id, role="admin"))
    audit(db, org.id, user.id, "organization.created", org.name)
    tenancy.provision(org.id)
    return _session(db, response, user, org.id)


@router.post("/login")
def login(body: Login, request: Request, response: Response, db: Session = Depends(get_db)):
    _limit(request)
    rate_limit(f"login:{body.email}", get_settings().auth_rate_limit_per_minute)
    user = db.scalar(select(User).where(User.email == body.email))
    if not check_password(body.password, user.password_hash if user else None) or user is None:
        audit(db, None, user.id if user else None, "login.failed")
        db.commit()
        raise HTTPException(401, "Wrong email or password.")
    query = select(Membership).where(Membership.user_id == user.id).order_by(Membership.created_at)
    if body.organization_id:
        query = query.where(Membership.org_id == body.organization_id)
    membership = db.scalar(query.limit(1))
    if not membership:
        raise HTTPException(403, "This account does not belong to an organisation.")
    audit(db, membership.org_id, user.id, "login")
    return _session(db, response, user, membership.org_id)


@router.post("/refresh")
def refresh(response: Response, db: Session = Depends(get_db), refresh_token: str | None = Cookie(None)):
    if not refresh_token:
        raise HTTPException(401, "Sign in to continue.")
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == digest(refresh_token)).with_for_update())
    now = datetime.now(timezone.utc)
    if not row or row.expires_at < now:
        raise HTTPException(401, "Your session has expired.")
    if row.used_at:  # a used token presented again: treat the whole chain as stolen
        db.execute(update(RefreshToken).where(RefreshToken.family == row.family).values(expires_at=now))
        audit(db, row.org_id, row.user_id, "session.reuse_detected")
        db.commit()
        raise HTTPException(401, "Your session has expired.")
    user = db.get(User, row.user_id)
    if not user or not db.scalar(select(Membership.id).where(Membership.user_id == row.user_id, Membership.org_id == row.org_id)):
        raise HTTPException(401, "You no longer have access to this organisation.")
    row.used_at = now
    return _session(db, response, user, row.org_id, row.family)


@router.post("/logout", status_code=204)
def logout(response: Response, db: Session = Depends(get_db), refresh_token: str | None = Cookie(None)):
    if refresh_token:
        family = db.scalar(select(RefreshToken.family).where(RefreshToken.token_hash == digest(refresh_token)))
        if family:
            db.execute(update(RefreshToken).where(RefreshToken.family == family)
                       .values(expires_at=datetime.now(timezone.utc)))
            db.commit()
    response.delete_cookie(COOKIE, path="/api/v1/auth")


@router.get("/me")
def me(who: Principal = Depends(principal), db: Session = Depends(get_db)):
    orgs = db.execute(select(Organization.id, Organization.name, Membership.role)
                      .join(Membership, Membership.org_id == Organization.id)
                      .where(Membership.user_id == who.user_id)).all()
    return {"id": who.user_id, "email": who.user.email, "name": who.user.name, "role": who.role,
            "is_super_admin": who.user.is_super_admin,
            "organization": {"id": who.org_id, "name": who.org.name, "plan": who.org.plan,
                             "currency": who.org.currency},
            "organizations": [{"id": i, "name": n, "role": r} for i, n, r in orgs]}


class Switch(BaseModel):
    organization_id: uuid.UUID


@router.post("/switch")
def switch(body: Switch, response: Response, who: Principal = Depends(principal), db: Session = Depends(get_db)):
    if not db.scalar(select(Membership.id).where(Membership.user_id == who.user_id,
                                                 Membership.org_id == body.organization_id)):
        raise HTTPException(404, "Not found.")
    audit(db, body.organization_id, who.user_id, "login.switched")
    return _session(db, response, db.get_one(User, who.user_id), body.organization_id)


class Profile(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    current_password: str | None = Field(None, max_length=128)
    new_password: str | None = Field(None, min_length=10, max_length=128)


@router.patch("/me", status_code=204)
def update_me(body: Profile, who: Principal = Depends(principal), db: Session = Depends(get_db)):
    user = db.get_one(User, who.user_id)
    if body.name:
        user.name = body.name.strip()
    if body.new_password:
        if not check_password(body.current_password or "", user.password_hash):
            raise HTTPException(400, "The current password is wrong.")
        user.password_hash = hash_password(body.new_password)
        db.execute(update(RefreshToken).where(RefreshToken.user_id == user.id)
                   .values(expires_at=datetime.now(timezone.utc)))
        db.execute(update(PasswordReset).where(PasswordReset.user_id == user.id, PasswordReset.used_at.is_(None))
                   .values(used_at=datetime.now(timezone.utc)))
        audit(db, who.org_id, user.id, "password.changed")
    db.commit()


def new_reset_token(db: Session, user: User) -> str:
    """Replaces any earlier link for this user. The caller commits."""
    now = datetime.now(timezone.utc)
    db.execute(update(PasswordReset).where(PasswordReset.user_id == user.id, PasswordReset.used_at.is_(None))
               .values(used_at=now))
    token = new_token()
    db.add(PasswordReset(user_id=user.id, token_hash=digest(token),
                         expires_at=now + timedelta(minutes=get_settings().password_reset_minutes)))
    return token


class Forgot(BaseModel):
    email: str
    _email = field_validator("email")(clean_email)


@router.get("/options")
def options():
    return {"password_reset_email": mail.enabled(), "registration": get_settings().allow_registration}


@router.post("/password/forgot", status_code=202)
def forgot_password(body: Forgot, request: Request, tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """Answers the same way whether or not the account exists."""
    _limit(request)
    rate_limit(f"forgot:{body.email}", 3)
    user = db.scalar(select(User).where(User.email == body.email))
    if user and mail.enabled():
        link = mail.reset_link(new_reset_token(db, user))
        audit(db, None, user.id, "password.reset_requested")
        db.commit()
        tasks.add_task(mail.send, user.email, "Reset your password",
                       f"Open this link to choose a new password:\n\n{link}\n\n"
                       f"It works once and expires in {get_settings().password_reset_minutes} minutes. "
                       "If you did not ask for it, ignore this email.\n")
    return {"detail": "If that account exists, a reset link has been sent."}


class Reset(BaseModel):
    token: str = Field(min_length=10, max_length=128)
    password: str = Field(min_length=10, max_length=128)


@router.post("/password/reset", status_code=204)
def reset_password(body: Reset, request: Request, db: Session = Depends(get_db)):
    """Sets the new password and signs the user out everywhere."""
    _limit(request)
    row = db.scalar(select(PasswordReset).where(PasswordReset.token_hash == digest(body.token)).with_for_update())
    now = datetime.now(timezone.utc)
    if not row or row.used_at or row.expires_at < now:
        raise HTTPException(400, "This reset link is invalid or has expired.")
    user = db.get_one(User, row.user_id)
    user.password_hash = hash_password(body.password)
    row.used_at = now
    db.execute(update(RefreshToken).where(RefreshToken.user_id == user.id).values(expires_at=now))
    audit(db, None, user.id, "password.reset")
    db.commit()


@router.post("/invitations/accept")
def accept(body: Accept, request: Request, response: Response, db: Session = Depends(get_db)):
    _limit(request)
    invite = db.scalar(select(Invitation).where(Invitation.token_hash == digest(body.token)).with_for_update())
    now = datetime.now(timezone.utc)
    if not invite or invite.accepted_at or invite.expires_at < now:
        raise HTTPException(400, "This invitation is invalid or has expired.")
    user = db.scalar(select(User).where(User.email == invite.email))
    if user and not check_password(body.password, user.password_hash):
        raise HTTPException(400, "You already have an account: enter its password to join.")
    if not user:
        user = User(id=uuid.uuid4(), email=invite.email, name=body.name.strip(),
                    password_hash=hash_password(body.password))
        db.add(user)
        db.flush()
    if not db.scalar(select(Membership.id).where(Membership.user_id == user.id, Membership.org_id == invite.org_id)):
        db.add(Membership(org_id=invite.org_id, user_id=user.id, role=invite.role))
    invite.accepted_at = now
    audit(db, invite.org_id, user.id, "invitation.accepted", invite.role)
    return _session(db, response, user, invite.org_id)
