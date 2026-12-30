"""Operator commands. `python -m backend.saas.admin promote you@example.com`

Super admin is granted only from the server's shell: registration never grants
it, because email addresses are not verified.

`python -m backend.saas.admin reset-link you@example.com` prints a password reset
link, for when email is not set up. Send it only to the account's owner.

`python -m backend.saas.admin reprovision` resets every organisation's database
role password; run it after changing SECRET_KEY.
"""
from __future__ import annotations

import sys

from sqlalchemy import select

from backend.saas import mail
from backend.saas.api.auth import new_reset_token
from backend.saas.config import get_settings
from backend.saas.db import Organization, SessionLocal, User, init_db
from backend.saas.tenancy import provision


def main() -> None:
    if sys.argv[1:] == ["reprovision"]:
        init_db()
        with SessionLocal() as db:
            ids = db.scalars(select(Organization.id)).all()
        for org_id in ids:
            provision(org_id)
        print(f"Reprovisioned {len(ids)} organisation(s).")
        return
    if len(sys.argv) != 3 or sys.argv[1] not in ("promote", "demote", "reset-link"):
        raise SystemExit("usage: python -m backend.saas.admin promote|demote|reset-link EMAIL, or reprovision")
    init_db()
    with SessionLocal.begin() as db:
        user = db.scalar(select(User).where(User.email == sys.argv[2].strip().lower()))
        if not user:
            raise SystemExit("No such user. Register first.")
        if sys.argv[1] == "reset-link":
            message = mail.reset_link(new_reset_token(db, user)) if get_settings().public_url else (
                f"/reset#{new_reset_token(db, user)}\n(Put your site's address in front; PUBLIC_URL is not set.)")
        else:
            user.is_super_admin = sys.argv[1] == "promote"
            message = "Done."
    print(message)


if __name__ == "__main__":
    main()
