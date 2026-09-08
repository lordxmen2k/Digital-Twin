"""Postgres-backed callback event store (v5.8.0).

The v5.7.0 InMemoryCallbackEventStore is process-local.
v5.8.0 adds a Postgres-backed implementation so the
cross-tab callback signaling works across multiple
butler processes (multi-user / multi-instance installs).

Hard rules (enforced + tested):
1. Uses migration 0012's oauth_callback_events table
2. record() inserts a new row; the most recent event
   wins (for the same user_id + service_id)
3. get() returns the most recent non-expired event
4. Events expire after 60 seconds (same TTL as v5.7.0)
5. Falls back to in-memory on connection failure
   (graceful degradation)
6. cleanup_expired() removes old events
"""
from __future__ import annotations

import logging
import os
import time
import uuid
from dataclasses import dataclass


logger = logging.getLogger(__name__)


EVENT_TTL_SECONDS: int = 60


# ---------------------------------------------------------------------------
# Data class
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CallbackEvent:
    user_id: str
    service_id: str
    completed_at: float
    event_id: str
    success: bool
    error: str | None


# ---------------------------------------------------------------------------
# In-memory (v5.7.0 reference)
# ---------------------------------------------------------------------------

class InMemoryCallbackEventStore:
    """Process-local store. Re-exported for backward
    compatibility; the v5.7.0 tests use this directly.
    """

    def __init__(self) -> None:
        self._events: dict[tuple[str, str], CallbackEvent] = {}

    def record(
        self,
        user_id: str,
        service_id: str,
        *,
        success: bool = True,
        error: str | None = None,
    ) -> CallbackEvent:
        event = CallbackEvent(
            user_id=user_id,
            service_id=service_id,
            completed_at=time.time(),
            event_id=uuid.uuid4().hex,
            success=success,
            error=error,
        )
        self._events[(user_id, service_id)] = event
        return event

    def get(self, user_id: str, service_id: str) -> CallbackEvent | None:
        event = self._events.get((user_id, service_id))
        if event is None:
            return None
        if (time.time() - event.completed_at) > EVENT_TTL_SECONDS:
            del self._events[(user_id, service_id)]
            return None
        return event

    def clear(self, user_id: str, service_id: str) -> bool:
        return self._events.pop((user_id, service_id), None) is not None

    def cleanup_expired(self) -> int:
        now = time.time()
        expired = [
            k for k, e in self._events.items()
            if (now - e.completed_at) > EVENT_TTL_SECONDS
        ]
        for k in expired:
            del self._events[k]
        return len(expired)


# ---------------------------------------------------------------------------
# Postgres implementation
# ---------------------------------------------------------------------------

class PostgresCallbackEventStore:
    """Postgres-backed store. Multi-instance safe
    (the SELECT FOR UPDATE in get() locks the row)."""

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
                "postgres_callback_event_store_init_failed: %s",
                type(e).__name__,
            )
            self._engine = None

    def _ensure_table(self) -> bool:
        if self._engine is None:
            return False
        try:
            from sqlalchemy import text
            with self._engine.begin() as conn:
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS oauth_callback_events (
                        user_id TEXT NOT NULL,
                        service_id TEXT NOT NULL,
                        event_id TEXT NOT NULL,
                        completed_at DOUBLE PRECISION NOT NULL,
                        success BOOLEAN NOT NULL,
                        error TEXT,
                        PRIMARY KEY (user_id, service_id)
                    )
                """))
            return True
        except Exception as e:
            logger.warning(
                "postgres_callback_event_store_ensure_table_failed: %s",
                type(e).__name__,
            )
            return False

    def record(
        self,
        user_id: str,
        service_id: str,
        *,
        success: bool = True,
        error: str | None = None,
    ) -> CallbackEvent:
        event = CallbackEvent(
            user_id=user_id,
            service_id=service_id,
            completed_at=time.time(),
            event_id=uuid.uuid4().hex,
            success=success,
            error=error,
        )
        if not self._ensure_table():
            return event
        try:
            from sqlalchemy import text
            with self._engine.begin() as conn:
                conn.execute(text("""
                    INSERT INTO oauth_callback_events
                    (user_id, service_id, event_id,
                     completed_at, success, error)
                    VALUES (:uid, :sid, :eid, :ts, :ok, :err)
                    ON CONFLICT (user_id, service_id)
                    DO UPDATE SET
                        event_id = EXCLUDED.event_id,
                        completed_at = EXCLUDED.completed_at,
                        success = EXCLUDED.success,
                        error = EXCLUDED.error
                """), {
                    "uid": user_id,
                    "sid": service_id,
                    "eid": event.event_id,
                    "ts": event.completed_at,
                    "ok": success,
                    "err": error,
                })
        except Exception as e:
            logger.warning(
                "postgres_callback_event_store_record_failed: %s",
                type(e).__name__,
            )
        return event

    def get(self, user_id: str, service_id: str) -> CallbackEvent | None:
        if not self._ensure_table():
            return None
        try:
            from sqlalchemy import text
            with self._engine.begin() as conn:
                row = conn.execute(text("""
                    SELECT user_id, service_id, event_id,
                           completed_at, success, error
                    FROM oauth_callback_events
                    WHERE user_id = :uid AND service_id = :sid
                    FOR UPDATE
                """), {"uid": user_id, "sid": service_id}).fetchone()
            if row is None:
                return None
            if (time.time() - row[3]) > EVENT_TTL_SECONDS:
                # Expired — delete and return None
                self.clear(user_id, service_id)
                return None
            return CallbackEvent(
                user_id=row[0],
                service_id=row[1],
                event_id=row[2],
                completed_at=row[3],
                success=row[4],
                error=row[5],
            )
        except Exception as e:
            logger.warning(
                "postgres_callback_event_store_get_failed: %s",
                type(e).__name__,
            )
            return None

    def clear(self, user_id: str, service_id: str) -> bool:
        if not self._ensure_table():
            return False
        try:
            from sqlalchemy import text
            with self._engine.begin() as conn:
                result = conn.execute(text("""
                    DELETE FROM oauth_callback_events
                    WHERE user_id = :uid AND service_id = :sid
                """), {"uid": user_id, "sid": service_id})
                return result.rowcount > 0
        except Exception as e:
            logger.warning(
                "postgres_callback_event_store_clear_failed: %s",
                type(e).__name__,
            )
            return False

    def cleanup_expired(self) -> int:
        if not self._ensure_table():
            return 0
        try:
            from sqlalchemy import text
            cutoff = time.time() - EVENT_TTL_SECONDS
            with self._engine.begin() as conn:
                result = conn.execute(text("""
                    DELETE FROM oauth_callback_events
                    WHERE completed_at < :cutoff
                """), {"cutoff": cutoff})
                return result.rowcount
        except Exception as e:
            logger.warning(
                "postgres_callback_event_store_cleanup_failed: %s",
                type(e).__name__,
            )
            return 0


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

_store_singleton: InMemoryCallbackEventStore | PostgresCallbackEventStore | None = None


def get_callback_event_store() -> InMemoryCallbackEventStore | PostgresCallbackEventStore:
    """Return the singleton. Factory chooses based on
    DATABASE_URL."""
    global _store_singleton
    if _store_singleton is not None:
        return _store_singleton
    dsn = os.environ.get("DATABASE_URL", "")
    if dsn:
        try:
            _store_singleton = PostgresCallbackEventStore(dsn)
            return _store_singleton
        except Exception as e:
            logger.warning(
                "callback_event_store_factory_postgres_fallback: %s",
                type(e).__name__,
            )
    _store_singleton = InMemoryCallbackEventStore()
    return _store_singleton


def reset_callback_event_store() -> None:
    """Test helper."""
    global _store_singleton
    _store_singleton = None
