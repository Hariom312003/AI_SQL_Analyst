"""Operator commands. `python -m backend.saas.admin promote you@example.com`

Super admin is granted only from the server's shell: registration never grants
it, because email addresses are not verified.
"""
from __future__ import annotations

import sys

from sqlalchemy import select

from backend.saas.db import SessionLocal, User, init_db


def main() -> None:
    if len(sys.argv) != 3 or sys.argv[1] not in ("promote", "demote"):
        raise SystemExit("usage: python -m backend.saas.admin promote|demote EMAIL")
    init_db()
    with SessionLocal.begin() as db:
        user = db.scalar(select(User).where(User.email == sys.argv[2].strip().lower()))
        if not user:
            raise SystemExit("No such user. Register first.")
        user.is_super_admin = sys.argv[1] == "promote"
    print("Done.")


if __name__ == "__main__":
    main()
