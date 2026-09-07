"""Postgres-backed credential store (v5.1).

Multi-user install support. The in-memory store (the v4.7.0
default) is fine for the local-first single-user install
(the butler runs on the user's own machine, no remote DB to
attack). When the user wants a multi-user install, they
switch to this Postgres store.

This is a thin wrapper around the user_credentials table
(migration 0007) that implements the same CredentialStore
Protocol as InMemoryCredentialStore.

Hard rules (enforced + tested in test_postgres_stores.py):
1. Same Protocol as InMemoryCredentialStore (drop-in
   replacement)
2. master_key is stored in user_preferences (same column
   as v4.7.0)
3. encrypted_value is BYTEA (Fernet ciphertext)
4. last_used_at is bumped on each successful fetch
5. Soft-revoke uses revoked_at (NULL = active)
6. Multi-user: each user_id is isolated
7. UNIQUE(user_id, service_id) — only one active credential
   per (user, service)
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.services.credentials_vault import (
    CredentialStore,
    StoredCredential,
    CredentialsError,
    CredentialsNotFoundError,
    CredentialsInvalidServiceError,
    encrypt_for_storage,
    decrypt_for_runner,
)


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Postgres-backed store
# ---------------------------------------------------------------------------

class PostgresCredentialStore:
    """Postgres implementation of CredentialStore. Used when
    DATABASE_URL is set (multi-user install).

    v5.1 ships the structure; the actual DB connection is
    expected to be a SQLAlchemy AsyncSession passed in by the
    chat orchestrator. Tests use a mock session.

    For the v5.1 release, we use synchronous SQLAlchemy
    (`create_engine` + `Session`) because the butler runs
    locally and the chat orchestrator can adapt async calls
    to sync via `asyncio.to_thread` (or we can swap to
    AsyncSession in v5.1.1 if needed).
    """

    def __init__(self, session_factory: Any) -> None:
        """Args:
            session_factory: a callable that returns a SQLAlchemy
            Session. e.g. `lambda: Session(bind=engine)`. The
            store does NOT manage the engine; the caller does.
        """
        self._session_factory = session_factory

    def _ensure_master_key(self, user_id: str) -> str:
        from cryptography.fernet import Fernet
        from sqlalchemy import select
        with self._session_factory() as session:
            # Get user_preferences for this user
            row = session.execute(
                select(UserPreferencesRow).where(
                    UserPreferencesRow.user_id == user_id
                )
            ).one_or_none()
            if row is None:
                # Create a new user_preferences row
                row = UserPreferencesRow(
                    user_id=user_id,
                    credentials_master_key=Fernet.generate_key().decode("ascii"),
                )
                session.add(row)
                session.commit()
                return row.credentials_master_key
            if row.credentials_master_key is None:
                row.credentials_master_key = Fernet.generate_key().decode("ascii")
                session.commit()
            return row.credentials_master_key

    def save_credential(
        self,
        user_id: str,
        service_id: str,
        encrypted_value: bytes,
        label: str | None,
    ) -> str:
        from sqlalchemy import select
        with self._session_factory() as session:
            # Find existing active credential for (user, service)
            existing = session.execute(
                select(UserCredentialRow).where(
                    UserCredentialRow.user_id == user_id,
                    UserCredentialRow.service_id == service_id,
                    UserCredentialRow.revoked_at.is_(None),
                )
            ).one_or_none()
            if existing is not None:
                existing.revoked_at = datetime.now(timezone.utc)
            row = UserCredentialRow(
                user_id=user_id,
                service_id=service_id,
                encrypted_value=encrypted_value,
                label=label,
            )
            session.add(row)
            session.commit()
            return str(row.id)

    def get_active_credential(
        self, user_id: str, service_id: str
    ) -> tuple[str, bytes] | None:
        from sqlalchemy import select
        with self._session_factory() as session:
            row = session.execute(
                select(UserCredentialRow).where(
                    UserCredentialRow.user_id == user_id,
                    UserCredentialRow.service_id == service_id,
                    UserCredentialRow.revoked_at.is_(None),
                )
            ).one_or_none()
            if row is None:
                return None
            return str(row.id), bytes(row.encrypted_value)

    def list_active_credentials(self, user_id: str) -> list[StoredCredential]:
        from sqlalchemy import select
        with self._session_factory() as session:
            rows = session.execute(
                select(UserCredentialRow).where(
                    UserCredentialRow.user_id == user_id,
                    UserCredentialRow.revoked_at.is_(None),
                )
            ).scalars().all()
            return [
                StoredCredential(
                    id=str(r.id),
                    user_id=r.user_id,
                    service_id=r.service_id,
                    label=r.label,
                    created_at=r.created_at,
                    last_used_at=r.last_used_at,
                    revoked_at=None,
                )
                for r in rows
            ]

    def revoke_credential(self, credential_id: str, user_id: str) -> bool:
        from sqlalchemy import select
        with self._session_factory() as session:
            row = session.execute(
                select(UserCredentialRow).where(
                    UserCredentialRow.id == credential_id,
                    UserCredentialRow.user_id == user_id,
                )
            ).one_or_none()
            if row is None or row.revoked_at is not None:
                return False
            row.revoked_at = datetime.now(timezone.utc)
            session.commit()
            return True

    def touch_last_used(self, credential_id: str) -> None:
        from sqlalchemy import select
        with self._session_factory() as session:
            row = session.execute(
                select(UserCredentialRow).where(
                    UserCredentialRow.id == credential_id,
                )
            ).one_or_none()
            if row is not None:
                row.last_used_at = datetime.now(timezone.utc)
                session.commit()


# ---------------------------------------------------------------------------
# ORM models (lightweight; matches migration 0007)
# ---------------------------------------------------------------------------

from sqlalchemy import Column, String, DateTime, LargeBinary, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import declarative_base


_Base = declarative_base()


class UserPreferencesRow(_Base):
    """user_preferences row, just the columns we need."""
    __tablename__ = "user_preferences"
    user_id = Column(UUID(as_uuid=False), primary_key=True)
    credentials_master_key = Column(String, nullable=True)


class UserCredentialRow(_Base):
    """user_credentials row, matches migration 0007."""
    __tablename__ = "user_credentials"
    id = Column(UUID(as_uuid=True), primary_key=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    service_id = Column(String(40), nullable=False)
    label = Column(String(120), nullable=True)
    encrypted_value = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)


class UserFactRow(_Base):
    """user_stated_facts row, matches migration 0008."""
    __tablename__ = "user_stated_facts"
    id = Column(UUID(as_uuid=True), primary_key=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    fact_key = Column(String(100), nullable=False)
    fact_value = Column(LargeBinary, nullable=False)  # JSONB serialized
    fact_source = Column(String(40), nullable=False, default="user_stated")
    source_turn_id = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False)
    last_confirmed_at = Column(DateTime(timezone=True), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=True)
