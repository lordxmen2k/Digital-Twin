"""Database migration utilities.

Helpers for the developer workflow:
  - `stamp` the DB to head (mark as migrated without running SQL, for existing DBs)
  - `revision` to autogenerate a new migration from model changes
  - `current` / `history` to inspect state

Run with: python -m app.db.migrate <command>
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parent.parent.parent


def _run_alembic(*args: str) -> int:
    """Run an alembic command in the backend dir, stream output."""
    cmd = ["alembic", *args]
    print(f"$ {' '.join(cmd)} (cwd={BACKEND_DIR})")
    result = subprocess.run(cmd, cwd=str(BACKEND_DIR), check=False)
    return result.returncode


def stamp_head() -> int:
    """Mark the DB as up-to-date with the current head revision without running SQL.

    Use this when you have an existing schema (created by the old init_db() runtime
    path) and want to switch to Alembic. After this, alembic will see no pending
    migrations until you add a new one.
    """
    return _run_alembic("stamp", "head")


def current() -> int:
    """Show the current DB revision."""
    return _run_alembic("current")


def history() -> int:
    """Show all migration revisions."""
    return _run_alembic("history", "--verbose")


def upgrade() -> int:
    """Apply all pending migrations."""
    return _run_alembic("upgrade", "head")


def downgrade(steps: str = "-1") -> int:
    """Roll back the last migration (or N migrations with `-- -N`)."""
    return _run_alembic("downgrade", steps)


def revision(message: str, autogenerate: bool = False) -> int:
    """Create a new migration file.

    `autogenerate=True` compares the current models against the DB and
    generates SQL for the diff. Use this for safe additive changes
    (CREATE TABLE, ADD COLUMN). For destructive changes, write SQL by hand.
    """
    args = ["revision", "-m", message]
    if autogenerate:
        args.append("--autogenerate")
    return _run_alembic(*args)


COMMANDS = {
    "stamp": stamp_head,
    "current": current,
    "history": history,
    "upgrade": upgrade,
    "downgrade": downgrade,
    "revision": revision,
}


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print("Usage: python -m app.db.migrate <command> [args]")
        print()
        print("Commands:")
        print("  stamp         Mark the DB as up-to-date with current head (no SQL)")
        print("  current       Show the current DB revision")
        print("  history       Show all migration revisions")
        print("  upgrade       Apply all pending migrations")
        print("  downgrade [-N]  Roll back the last N migrations (default: 1)")
        print("  revision <message> [--autogenerate]  Create a new migration file")
        return 1
    cmd = sys.argv[1]
    fn = COMMANDS[cmd]
    if cmd == "revision":
        if len(sys.argv) < 3:
            print("Usage: python -m app.db.migrate revision <message> [--autogenerate]")
            return 1
        message = sys.argv[2]
        auto = "--autogenerate" in sys.argv
        return fn(message, autogenerate=auto)
    if cmd == "downgrade":
        if len(sys.argv) >= 3:
            return fn(sys.argv[2])
    return fn()


if __name__ == "__main__":
    sys.exit(main())
