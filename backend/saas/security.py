"""Passwords, tokens, roles and rate limits."""
from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
import redis
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from fastapi import Depends, HTTPException, Request
from loguru import logger
from sqlalchemy.orm import Session

from backend.saas.config import get_settings
from backend.saas.db import AuditLog, Membership, Organization, User, get_db

ROLES = {"viewer": 1, "analyst": 2, "manager": 3, "admin": 4}
_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))
_redis: redis.Redis | None = None


def cache() -> redis.Redis:
    global _redis
    if _redis is None:
        _redis = redis.Redis.from_url(get_settings().redis_url, socket_timeout=1,
                                      socket_connect_timeout=1, decode_responses=True)
    return _redis


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def check_password(password: str, stored: str | None) -> bool:
    try:  # verify something even for unknown users, so timing does not reveal them
        _hasher.verify(stored or _DUMMY_HASH, password)
    except Argon2Error:
        return False
    return stored is not None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def access_token(user_id: uuid.UUID, org_id: uuid.UUID) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    claims = {"sub": str(user_id), "org": str(org_id), "iat": now,
              "exp": now + timedelta(minutes=settings.access_token_minutes)}
    return jwt.encode(claims, settings.secret_key, algorithm="HS256")


@dataclass(frozen=True)
class Principal:
    user: User
    org: Organization
    role: str

    @property
    def org_id(self) -> uuid.UUID:
        return self.org.id

    @property
    def user_id(self) -> uuid.UUID:
        return self.user.id


def rate_limit(key: str, per_minute: int) -> None:
    """Fixed one-minute window. Fails open (with a warning) if Redis is down."""
    bucket = f"rl:{key}:{int(time.time() // 60)}"
    try:
        pipe = cache().pipeline()
        pipe.incr(bucket)
        pipe.expire(bucket, 90)
        count = pipe.execute()[0]
    except redis.RedisError as exc:
        logger.warning("Rate limiting unavailable: {}", exc)
        return
    if count > per_minute:
        raise HTTPException(429, "Too many requests. Try again in a minute.", {"Retry-After": "60"})


def principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    """The authenticated user and organisation. Role and membership are read from
    the database on every request, so removing someone takes effect at once."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Sign in to continue.")
    try:
        claims = jwt.decode(token, get_settings().secret_key, algorithms=["HS256"],
                            options={"require": ["exp", "sub", "org"]})
        user_id, org_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["org"])
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(401, "Your session is invalid or has expired.") from exc
    membership = db.query(Membership).filter_by(user_id=user_id, org_id=org_id).one_or_none()
    user, org = db.get(User, user_id), db.get(Organization, org_id)
    if not membership or not user or not org:
        raise HTTPException(401, "You no longer have access to this organisation.")
    if not org.active:
        raise HTTPException(403, "This organisation is suspended.")
    rate_limit(f"user:{user_id}", get_settings().rate_limit_per_minute)
    role = membership.role
    # Return the connection to the pool: this dependency and the endpoint run at
    # different times, and holding it in between can exhaust the pool under load.
    db.commit()
    return Principal(user, org, role)


def require(role: str):
    def check(who: Principal = Depends(principal)) -> Principal:
        if ROLES[who.role] < ROLES[role]:
            raise HTTPException(403, f"This needs the {role} role or higher.")
        return who
    return check


def super_admin(who: Principal = Depends(principal)) -> Principal:
    if not who.user.is_super_admin:
        raise HTTPException(403, "Super admin only.")
    return who


def audit(db: Session, org_id: uuid.UUID | None, user_id: uuid.UUID | None, action: str, detail: str = "") -> None:
    db.add(AuditLog(org_id=org_id, user_id=user_id, action=action, detail=detail[:255]))
