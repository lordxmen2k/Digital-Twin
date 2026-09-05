"""Async database session setup."""
from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings
from app.db.models import Base

settings = get_settings()

engine = create_async_engine(
    settings.database_url,
    echo=settings.debug,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def init_db() -> None:
    """Initialize the database: ensure pgvector extension is enabled.

    Schema is managed by Alembic (run `alembic upgrade head` on first setup).
    This function is kept as a safety net for `start_dev.sh` to make sure the
    pgvector extension is enabled before Alembic tries to migrate.
    """
    async with engine.begin() as conn:
        # Enable pgvector extension (required by Vector columns).
        # Idempotent — safe to call on every startup.
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))


async def _alembic_upgrade_head() -> None:
    """Run Alembic migrations to head. Sync helper run from startup.

    Uses the synchronous migration API because Alembic itself is sync. We
    do this in a thread to avoid blocking the event loop.
    """
    import asyncio
    from pathlib import Path
    import subprocess

    backend_dir = Path(__file__).resolve().parent.parent.parent
    if not (backend_dir / "alembic.ini").exists():
        return  # No alembic config — nothing to do

    def _run_alembic() -> str:
        result = subprocess.run(
            ["alembic", "upgrade", "head"],
            cwd=str(backend_dir),
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"alembic upgrade failed: {result.stderr or result.stdout}"
            )
        return result.stdout

    await asyncio.to_thread(_run_alembic)


async def _apply_migrations(conn) -> None:
    """DEPRECATED: kept for backward compat. Use Alembic instead.

    Old idempotent migrations for v0.5.x. New changes should be Alembic
    revisions under backend/migrations/versions/.
    """
    await conn.execute(text(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255)"
    ))
    await conn.execute(text(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS name VARCHAR(100)"
    ))
    await conn.execute(text(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMP WITH TIME ZONE"
    ))


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that yields an async DB session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
