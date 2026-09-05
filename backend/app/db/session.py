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
    """Initialize the database: enable pgvector extension + create all tables.

    Also applies incremental schema migrations for new columns on existing tables.
    Idempotent — safe to call multiple times.
    """
    async with engine.begin() as conn:
        # Enable pgvector extension (requires the pgvector image; no-op on non-pgvector DBs)
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        # Create all tables (no-op if they exist)
        await conn.run_sync(Base.metadata.create_all)
        # Incremental migrations: add new columns to existing tables
        await _apply_migrations(conn)


async def _apply_migrations(conn) -> None:
    """Apply incremental schema migrations for columns added after the initial create_all.

    Add new migrations here as the schema evolves. Each migration should be idempotent
    (use IF NOT EXISTS or check first).
    """
    # Migration: add password_hash and name to users table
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
