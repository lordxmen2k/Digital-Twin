"""CLI utilities for admin tasks. Run with: python -m app.cli <command> [args]

Examples:
  python -m app.cli set-password user@example.com newpassword123
  python -m app.cli list-users
"""
from __future__ import annotations

import asyncio
import sys

import structlog
from sqlalchemy import select

from app.db.models import User
from app.db.session import AsyncSessionLocal
from app.services.auth import hash_password

logger = structlog.get_logger(__name__)


async def list_users():
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(User).order_by(User.created_at.desc()))
        users = list(result.scalars().all())
        if not users:
            print("No users found.")
            return
        print(f"{'Email':<40} {'Telegram ID':<15} {'Onboarded':<12} {'Created':<25}")
        print("-" * 95)
        for u in users:
            email = u.email or "(no email)"
            tg = str(u.telegram_id) if u.telegram_id else "-"
            onboarded = "yes" if u.onboarding_completed else "no"
            created = u.created_at.strftime("%Y-%m-%d %H:%M:%S")
            print(f"{email:<40} {tg:<15} {onboarded:<12} {created:<25}")


async def set_password(email: str, password: str):
    if len(password) < 8:
        print("ERROR: password must be at least 8 characters")
        sys.exit(1)
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        if not user:
            print(f"ERROR: no user found with email {email}")
            sys.exit(1)
        user.password_hash = hash_password(password)
        await db.commit()
        print(f"✓ Set password for {email} (user_id={user.id})")


async def delete_user(email: str):
    """Delete a user and all their data. DANGEROUS."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        if not user:
            print(f"ERROR: no user found with email {email}")
            sys.exit(1)
        await db.delete(user)
        await db.commit()
        print(f"✓ Deleted user {email}")


async def link_telegram(email: str, telegram_id: int):
    """Link a Telegram user ID to an existing account."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        if not user:
            print(f"ERROR: no user found with email {email}")
            sys.exit(1)
        user.telegram_id = telegram_id
        await db.commit()
        print(f"✓ Linked telegram_id={telegram_id} to {email}")


def main():
    if len(sys.argv) < 2:
        print("Usage: python -m app.cli <command> [args]")
        print()
        print("Commands:")
        print("  list-users                       List all users in the DB")
        print("  set-password <email> <password>  Set/reset a user's password")
        print("  delete-user <email>              Delete a user and all their data")
        print("  link-telegram <email> <id>       Link a Telegram user ID to an account")
        sys.exit(1)

    command = sys.argv[1]
    if command == "list-users":
        asyncio.run(list_users())
    elif command == "set-password":
        if len(sys.argv) != 4:
            print("Usage: python -m app.cli set-password <email> <password>")
            sys.exit(1)
        asyncio.run(set_password(sys.argv[2], sys.argv[3]))
    elif command == "delete-user":
        if len(sys.argv) != 3:
            print("Usage: python -m app.cli delete-user <email>")
            sys.exit(1)
        asyncio.run(delete_user(sys.argv[2]))
    elif command == "link-telegram":
        if len(sys.argv) != 4:
            print("Usage: python -m app.cli link-telegram <email> <telegram_id>")
            sys.exit(1)
        asyncio.run(link_telegram(sys.argv[2], int(sys.argv[3])))
    else:
        print(f"Unknown command: {command}")
        sys.exit(1)


if __name__ == "__main__":
    main()
