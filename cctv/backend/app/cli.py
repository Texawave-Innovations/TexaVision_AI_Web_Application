"""Operator commands (run from the backend folder, with the project's virtualenv):

  python -m app.cli create-superadmin --email you@example.com --name "Your Name"
  python -m app.cli purge-occupancy-records --days 365            # DRY RUN: only reports how many rows would be removed
  python -m app.cli purge-occupancy-records --days 365 --execute  # really deletes (raw seat-state samples only)

The password is typed at a hidden prompt (or piped on stdin with --stdin); it is never accepted as an argument and never printed.
Nothing is overwritten: an existing e-mail address is refused. A Super Admin belongs to no organization and can link cameras.yaml
cameras to organizations (Super Admin -> Legacy cameras), which controls who can watch them."""
from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select

from .core.database import AsyncSessionLocal
from .core.security import hash_password
from .models.auth import Role, User
from .models.occupancy import OccupancyRecord


async def create_superadmin(email: str, name: str, password: str) -> str:
    email = email.strip().lower()
    async with AsyncSessionLocal() as db:
        if (await db.execute(select(User.id).where(User.email == email))).first():
            return f"Refused: {email} already exists (nothing was changed)."
        from datetime import datetime, timezone
        db.add(User(email=email, hashed_password=hash_password(password), full_name=name.strip() or "Super Admin",
                    role=Role.SUPER_ADMIN, is_active=True, is_verified=True, password_changed_at=datetime.now(timezone.utc)))
        await db.commit()
    return f"Created Super Admin {email}."


async def purge_occupancy_records(days: int, execute: bool = False, batch: int = 5000) -> str:
    """Retention for the raw seat-state samples (`occupancy_records`) only. Occupancy EVENTS, notifications, audit logs and every
    other business record are never touched. Dry run by default; nothing is scheduled automatically."""
    if days < 30:
        return "Refused: retention must be at least 30 days."
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    async with AsyncSessionLocal() as db:
        total = (await db.execute(select(func.count()).select_from(OccupancyRecord).where(OccupancyRecord.detected_at < cutoff))).scalar_one()
        if not execute:
            return f"Dry run: {total} occupancy record(s) older than {days} days would be deleted. Re-run with --execute to delete them."
        done = 0
        while True:
            ids = (await db.execute(select(OccupancyRecord.id).where(OccupancyRecord.detected_at < cutoff).limit(batch))).scalars().all()
            if not ids:
                break
            await db.execute(delete(OccupancyRecord).where(OccupancyRecord.id.in_(ids)))
            await db.commit()
            done += len(ids)
    return f"Deleted {done} occupancy record(s) older than {days} days."


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-superadmin", help="create a platform (Super Admin) account")
    c.add_argument("--email", required=True)
    c.add_argument("--name", default="Super Admin")
    c.add_argument("--stdin", action="store_true", help="read the password from stdin instead of prompting")
    r = sub.add_parser("purge-occupancy-records", help="retention for raw occupancy samples (dry run unless --execute)")
    r.add_argument("--days", type=int, required=True)
    r.add_argument("--execute", action="store_true")
    a = p.parse_args(argv)
    if a.cmd == "purge-occupancy-records":
        print(asyncio.run(purge_occupancy_records(a.days, a.execute)))
        return 0
    if a.cmd == "create-superadmin":
        pw = sys.stdin.readline().rstrip("\r\n") if a.stdin else getpass.getpass("Password (min 10 characters): ")
        if len(pw) < 10 or len(pw) > 128:
            print("Password must be 10-128 characters.")
            return 1
        if not a.stdin and getpass.getpass("Repeat password: ") != pw:
            print("Passwords do not match.")
            return 1
        print(asyncio.run(create_superadmin(a.email, a.name, pw)))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
