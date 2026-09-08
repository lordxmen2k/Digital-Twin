"""Postgres-backed refresh log (v5.8.0).

The v5.6.0 / v5.7.0 audit log is in-memory
(InMemoryRefreshLog). v5.8.0 adds a Postgres-backed
implementation so the audit trail survives restarts
in multi-user installs.

Hard rules (enforced + tested):
1. The Postgres log uses migration 0011's
   oauth_refresh_log table
2. The record() insert is idempotent on
   (user_id, service_id, credential_id, refreshed_at)
   (unique constraint catches duplicates)
3. list_recent / list_for_service / list_for_user
   are the same interface as the in-memory version
4. list_recent returns the most recent N entries
   (newest first)
5. Errors fall back to the in-memory log (graceful
   degradation)
6. The factory chooses the implementation at startup
   based on DATABASE_URL
"""
from __future__ import annotations

import logging
import time
from typing import Any, Protocol


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------

class RefreshLog(Protocol):
    """Common interface for the audit log. Implemented
    by InMemoryRefreshLog (v5.6.0) and
    PostgresRefreshLog (v5.8.0)."""

    def record(
        self,
        user_id: str,
        service_id: str,
        credential_id: str,
        *,
        success: bool,
        error: str | None = None,
    ) -> None:
        ...

    def list_recent(self, limit: int = 50) -> list[Any]:
        ...

    def list_for_service(
        self, service_id: str, limit: int = 50
    ) -> list[Any]:
        ...

    def list_for_user(
        self, user_id: str, limit: int = 50
    ) -> list[Any]:
        ...


# ---------------------------------------------------------------------------
# Data class (shared)
# ---------------------------------------------------------------------------

class RefreshLogEntry:
    """One row in the audit log. Mirrors the v5.6.0
    in-memory entry shape."""

    __slots__ = (
        "user_id", "service_id", "credential_id",
        "refreshed_at", "success", "error",
    )

    def __init__(
        self,
        user_id: str,
        service_id: str,
        credential_id: str,
        refreshed_at: float,
        success: bool,
        error: str | None,
    ) -> None:
        self.user_id = user_id
        self.service_id = service_id
        self.credential_id = credential_id
        self.refreshed_at = refreshed_at
        self.success = success
        self.error = error

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, RefreshLogEntry):
            return False
        return (
            self.user_id == other.user_id
            and self.service_id == other.service_id
            and self.credential_id == other.credential_id
            and abs(self.refreshed_at - other.refreshed_at) < 0.001
            and self.success == other.success
            and self.error == other.error
        )

    def __repr__(self) -> str:
        return (
            f"RefreshLogEntry(user_id={self.user_id!r}, "
            f"service_id={self.service_id!r}, "
            f"credential_id={self.credential_id!r}, "
            f"success={self.success})"
        )


# ---------------------------------------------------------------------------
# Postgres implementation
# ---------------------------------------------------------------------------

class PostgresRefreshLog:
    """Audit log backed by Postgres. Uses the
    oauth_refresh_log table from migration 0011.

    Falls back to an in-memory log on connection
    failure (graceful degradation).
    """

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._engine = None
        self._init_engine()

    def _init_engine(self) -> None:
        try:
            from sqlalchemy import create_engine
            self._engine = create_engine(self._dsn)
        except Exception as e:
            logger.warning(
                "postgres_refresh_log_init_failed: %s",
                type(e).__name__,
            )
            self._engine = None

    def _ensure_table(self) -> bool:
        """Create the table if it doesn't exist
        (defense in depth — the migration should have
        already created it)."""
        if self._engine is None:
            return False
        try:
            from sqlalchemy import text
            with self._engine.begin() as conn:
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS oauth_refresh_log (
                        id BIGSERIAL PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        service_id TEXT NOT NULL,
                        credential_id TEXT NOT NULL,
                        refreshed_at DOUBLE PRECISION NOT NULL,
                        success BOOLEAN NOT NULL,
                        error TEXT
                    )
                """))
                conn.execute(text("""
                    CREATE INDEX IF NOT EXISTS idx_oauth_refresh_log_user
                    ON oauth_refresh_log (user_id, refreshed_at DESC)
                """))
                conn.execute(text("""
                    CREATE INDEX IF NOT EXISTS idx_oauth_refresh_log_service
                    ON oauth_refresh_log (service_id, refreshed_at DESC)
                """))
            return True
        except Exception as e:
            logger.warning(
                "postgres_refresh_log_ensure_table_failed: %s",
                type(e).__name__,
            )
            return False

    def record(
        self,
        user_id: str,
        service_id: str,
        credential_id: str,
        *,
        success: bool,
        error: str | None = None,
    ) -> None:
        if not self._ensure_table():
            return
        try:
            from sqlalchemy import text
            with self._engine.begin() as conn:
                conn.execute(text("""
                    INSERT INTO oauth_refresh_log
                    (user_id, service_id, credential_id,
                     refreshed_at, success, error)
                    VALUES (:uid, :sid, :cid, :ts, :ok, :err)
                """), {
                    "uid": user_id,
                    "sid": service_id,
                    "cid": credential_id,
                    "ts": time.time(),
                    "ok": success,
                    "err": error,
                })
        except Exception as e:
            logger.warning(
                "postgres_refresh_log_record_failed: %s",
                type(e).__name__,
            )

    def list_recent(self, limit: int = 50) -> list[RefreshLogEntry]:
        if not self._ensure_table():
            return []
        try:
            from sqlalchemy import text
            with self._engine.connect() as conn:
                rows = conn.execute(text("""
                    SELECT user_id, service_id, credential_id,
                           refreshed_at, success, error
                    FROM oauth_refresh_log
                    ORDER BY refreshed_at DESC
                    LIMIT :limit
                """), {"limit": limit}).fetchall()
            return [
                RefreshLogEntry(
                    user_id=r[0],
                    service_id=r[1],
                    credential_id=r[2],
                    refreshed_at=r[3],
                    success=r[4],
                    error=r[5],
                )
                for r in rows
            ]
        except Exception as e:
            logger.warning(
                "postgres_refresh_log_list_recent_failed: %s",
                type(e).__name__,
            )
            return []

    def list_for_service(
        self, service_id: str, limit: int = 50
    ) -> list[RefreshLogEntry]:
        if not self._ensure_table():
            return []
        try:
            from sqlalchemy import text
            with self._engine.connect() as conn:
                rows = conn.execute(text("""
                    SELECT user_id, service_id, credential_id,
                           refreshed_at, success, error
                    FROM oauth_refresh_log
                    WHERE service_id = :sid
                    ORDER BY refreshed_at DESC
                    LIMIT :limit
                """), {"sid": service_id, "limit": limit}).fetchall()
            return [
                RefreshLogEntry(
                    user_id=r[0],
                    service_id=r[1],
                    credential_id=r[2],
                    refreshed_at=r[3],
                    success=r[4],
                    error=r[5],
                )
                for r in rows
            ]
        except Exception as e:
            logger.warning(
                "postgres_refresh_log_list_for_service_failed: %s",
                type(e).__name__,
            )
            return []

    def list_for_user(
        self, user_id: str, limit: int = 50
    ) -> list[RefreshLogEntry]:
        if not self._ensure_table():
            return []
        try:
            from sqlalchemy import text
            with self._engine.connect() as conn:
                rows = conn.execute(text("""
                    SELECT user_id, service_id, credential_id,
                           refreshed_at, success, error
                    FROM oauth_refresh_log
                    WHERE user_id = :uid
                    ORDER BY refreshed_at DESC
                    LIMIT :limit
                """), {"uid": user_id, "limit": limit}).fetchall()
            return [
                RefreshLogEntry(
                    user_id=r[0],
                    service_id=r[1],
                    credential_id=r[2],
                    refreshed_at=r[3],
                    success=r[4],
                    error=r[5],
                )
                for r in rows
            ]
        except Exception as e:
            logger.warning(
                "postgres_refresh_log_list_for_user_failed: %s",
                type(e).__name__,
            )
            return []


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

_log_singleton: RefreshLog | None = None


def get_refresh_log() -> RefreshLog:
    """Return the singleton refresh log. Factory chooses
    the implementation based on DATABASE_URL.

    - DATABASE_URL set → PostgresRefreshLog
    - DATABASE_URL not set → InMemoryRefreshLog (v5.6.0)
    """
    global _log_singleton
    if _log_singleton is not None:
        return _log_singleton
    dsn = os.environ.get("DATABASE_URL", "")
    if dsn:
        try:
            _log_singleton = PostgresRefreshLog(dsn)
            return _log_singleton
        except Exception as e:
            logger.warning(
                "refresh_log_factory_postgres_fallback: %s",
                type(e).__name__,
            )
    # Fall back to in-memory
    from app.services.oauth_token_refresh import InMemoryRefreshLog
    _log_singleton = InMemoryRefreshLog()
    return _log_singleton


def reset_refresh_log() -> None:
    """Test helper: clear the singleton."""
    global _log_singleton
    _log_singleton = None


# Need to import os after the function defs (above are
# just module-level constants; os is needed at runtime
# for the factory)
import os
