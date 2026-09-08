"""Postgres-backed OAuth state store (v5.3.0).

The v5.2.0 OAuth state store is in-memory. If the butler
restarts mid-OAuth-dance, the user has to start over.

v5.3.0 ships a Postgres-backed store that survives restarts.
Same Protocol as InMemoryOAuthStateStore. The factory
auto-routes based on DATABASE_URL (same pattern as the
v5.1.0 credential + fact stores).

Storage model: one row per state token. PK is the state
token itself (already random + URL-safe). Index on
created_at for the periodic cleanup.
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from sqlalchemy import Column, String, DateTime, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import declarative_base

from app.services.oauth_flow import (
    InMemoryOAuthStateStore,
    OAuthState,
    OAuthStateStore,
    STATE_EXPIRY_SECONDS,
)


logger = logging.getLogger(__name__)

_Base = declarative_base()


class OAuthStateRow(_Base):
    """oauth_state row (matches migration 0009)."""
    __tablename__ = "oauth_state"
    state_token = Column(String(64), primary_key=True)
    user_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    service_id = Column(String(40), nullable=False)
    code_verifier = Column(String(128), nullable=True)
    redirect_after = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False)


class PostgresOAuthStateStore:
    """Postgres implementation of OAuthStateStore. Used when
    DATABASE_URL is set (multi-user install).

    The store's main difference from the in-memory one: the
    consume_state method must be atomic (a get-and-delete in
    a single transaction) so a concurrent callback can't
    double-consume the same state.
    """

    def __init__(self, session_factory: Any) -> None:
        self._session_factory = session_factory

    def save_state(
        self,
        state_token: str,
        user_id: str,
        service_id: str,
        code_verifier: str | None = None,
        redirect_after: str | None = None,
    ) -> None:
        from datetime import datetime, timezone
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        with self._session_factory() as session:
            # UPSERT (state_token is the PK)
            stmt = pg_insert(OAuthStateRow).values(
                state_token=state_token,
                user_id=uuid.UUID(user_id),
                service_id=service_id,
                code_verifier=code_verifier,
                redirect_after=redirect_after,
                created_at=datetime.now(timezone.utc),
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["state_token"],
                set_={
                    "user_id": stmt.excluded.user_id,
                    "service_id": stmt.excluded.service_id,
                    "code_verifier": stmt.excluded.code_verifier,
                    "redirect_after": stmt.excluded.redirect_after,
                    "created_at": stmt.excluded.created_at,
                },
            )
            session.execute(stmt)
            session.commit()

    def consume_state(self, state_token: str) -> OAuthState | None:
        """Atomic get-and-delete. Uses SELECT ... FOR UPDATE
        to prevent double-consumption under concurrent
        callbacks."""
        from sqlalchemy import select, delete
        with self._session_factory() as session:
            # Try to find + lock the row
            row = session.execute(
                select(OAuthStateRow).where(
                    OAuthStateRow.state_token == state_token,
                ).with_for_update()
            ).one_or_none()
            if row is None:
                return None
            # Check expiry
            now = time.time()
            from datetime import timezone
            created_at_ts = row.created_at.replace(
                tzinfo=timezone.utc
            ).timestamp()
            if (now - created_at_ts) > STATE_EXPIRY_SECONDS:
                # Expired: delete + return None
                session.delete(row)
                session.commit()
                logger.warning(
                    "oauth_state_expired_postgres: state=%s...",
                    state_token[:8],
                )
                return None
            # Build the OAuthState
            state = OAuthState(
                state_token=row.state_token,
                user_id=str(row.user_id),
                service_id=row.service_id,
                code_verifier=row.code_verifier,
                redirect_after=row.redirect_after,
                created_at=created_at_ts,
            )
            # Atomic delete (we hold the row lock)
            session.delete(row)
            session.commit()
            return state

    def cleanup_expired(self) -> int:
        """Sweep expired state tokens. Returns the count of
        tokens removed. Call periodically to keep the table
        bounded."""
        from sqlalchemy import delete
        from datetime import datetime, timedelta, timezone
        cutoff = datetime.now(timezone.utc) - timedelta(
            seconds=STATE_EXPIRY_SECONDS
        )
        with self._session_factory() as session:
            result = session.execute(
                delete(OAuthStateRow).where(
                    OAuthStateRow.created_at < cutoff
                )
            )
            session.commit()
            return result.rowcount
