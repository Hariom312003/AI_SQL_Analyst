"""Operator commands. `python -m backend.saas.admin promote you@example.com`

Super admin is granted only from the server's shell: registration never grants
it, because email addresses are not verified.

`python -m backend.saas.admin reprovision` resets every organisation's database
role password; run it after changing SECRET_KEY.
"""
from __future__ import annotations

import sys

from sqlalchemy import select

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
    if len(sys.argv) != 3 or sys.argv[1] not in ("promote", "demote"):
        raise SystemExit("usage: python -m backend.saas.admin promote|demote EMAIL, or reprovision")
    init_db()
    with SessionLocal.begin() as db:
        user = db.scalar(select(User).where(User.email == sys.argv[2].strip().lower()))
        if not user:
            raise SystemExit("No such user. Register first.")
        user.is_super_admin = sys.argv[1] == "promote"
    print("Done.")


if __name__ == "__main__":
    main()
