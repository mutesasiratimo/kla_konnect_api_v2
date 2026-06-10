#!/usr/bin/env python3
"""Set a user's password and superadmin role (users.role_id + user_roles)."""
from __future__ import annotations

import argparse
import os
import sys
import uuid
from datetime import datetime, timezone

import psycopg2

from app.auth.security import get_password_hash
from app.core.config import get_settings


def _db_url() -> str:
    url = os.environ.get("DATABASE_URL") or get_settings().DATABASE_URL or ""
    if not url:
        raise SystemExit("DATABASE_URL is not set.")
    return url.replace("postgresql+psycopg2://", "postgresql://").replace(
        "postgresql+asyncpg://", "postgresql://"
    )


def set_superadmin(email: str, password: str | None, actor: str) -> None:
    role_id = "superadmin"
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    conn = psycopg2.connect(_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM users WHERE lower(email) = lower(%s) AND datedeleted IS NULL",
                (email,),
            )
            row = cur.fetchone()
            if not row:
                raise SystemExit(f"User not found: {email}")

            user_id = row[0]

            if password is not None:
                hashed = get_password_hash(password)
                cur.execute(
                    """
                    UPDATE users
                    SET hashed_password = %s,
                        role_id = %s,
                        is_active = true,
                        is_verified = true,
                        dateupdated = %s,
                        updatedby = %s
                    WHERE id = %s
                    """,
                    (hashed, role_id, now, actor, user_id),
                )
            else:
                cur.execute(
                    """
                    UPDATE users
                    SET role_id = %s,
                        dateupdated = %s,
                        updatedby = %s
                    WHERE id = %s
                    """,
                    (role_id, now, actor, user_id),
                )

            cur.execute(
                "SELECT id FROM user_roles WHERE user_id = %s AND datedeleted IS NULL",
                (user_id,),
            )
            link = cur.fetchone()
            if link:
                cur.execute(
                    """
                    UPDATE user_roles
                    SET role_id = %s, dateupdated = %s, updatedby = %s
                    WHERE id = %s
                    """,
                    (role_id, now, actor, link[0]),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO user_roles (
                        id, user_id, role_id, datecreated, createdby, dateupdated, updatedby
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (str(uuid.uuid4()), user_id, role_id, now, actor, now, actor),
                )

        conn.commit()
    finally:
        conn.close()

    if password is not None:
        print(f"OK: {email} -> role={role_id}, password updated, user_id={user_id}")
    else:
        print(f"OK: {email} -> role={role_id}, password unchanged, user_id={user_id}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Promote a user to superadmin.")
    parser.add_argument("--email", default="superadmin@email.com")
    parser.add_argument("--password", default=None, help="Omit to leave password unchanged.")
    parser.add_argument("--actor", default="set_superadmin.py")
    args = parser.parse_args()
    set_superadmin(args.email, args.password, args.actor)


if __name__ == "__main__":
    main()
