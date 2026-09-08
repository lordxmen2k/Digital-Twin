"""Postgres-backed retention policy store (v5.5.0).

The v5.4.0 retention policy store is in-memory. For
multi-user installs (Postgres + multiple users), the
override needs to survive restarts. Same pattern as
the v5.1.0 credentials / facts stores and the v5.3.0
OAuth state store.

The factory auto-routes based on DATABASE_URL (same
as the other v5.1.0 factories).
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Column, DateTime, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import declarative_base

from app.services.backup_user_policy import (
    DEFAULT_RETENTION,
    MIN_RETENTION,
    MAX_RETENTION,
    RetentionPolicyError,
    UserRetentionPolicy,
    _validate_value,
)


logger = logging.getLogger(__name__)

_Base = declarative_base()


class RetentionPolicyRow(_Base):
    """retention_policy row (matches migration 0010)."""
    __tablename__ = "retention_policy"
    user_id = Column(UUID(as_uuid=True), primary_key=True)
    daily = Column(Integer, nullable=False, default=DEFAULT_RETENTION["daily"])
    weekly = Column(Integer, nullable=False, default=DEFAULT_RETENTION["weekly"])
    monthly = Column(Integer, nullable=False, default=DEFAULT_RETENTION["monthly"])
    created_at = Column(DateTime(timezone=True), nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=False)


class PostgresRetentionPolicyStore:
    """Postgres implementation of the retention policy store.

    Mirrors the InMemoryRetentionPolicyStore API: get,
    set, get_or_default, clear, list_all.
    """

    def __init__(self, session_factory: Any) -> None:
        self._session_factory = session_factory

    def get(self, user_id: str) -> UserRetentionPolicy | None:
        with self._session_factory() as session:
            row = session.query(RetentionPolicyRow).filter_by(
                user_id=uuid.UUID(user_id)
            ).one_or_none()
            if row is None:
                return None
            return UserRetentionPolicy(
                user_id=str(row.user_id),
                daily=row.daily,
                weekly=row.weekly,
                monthly=row.monthly,
            )

    def set(self, policy: UserRetentionPolicy) -> None:
        # Validate before writing
        _validate_value("daily", policy.daily)
        _validate_value("weekly", policy.weekly)
        _validate_value("monthly", policy.monthly)
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            row = session.query(RetentionPolicyRow).filter_by(
                user_id=uuid.UUID(policy.user_id)
            ).one_or_none()
            if row is None:
                row = RetentionPolicyRow(
                    user_id=uuid.UUID(policy.user_id),
                    daily=policy.daily,
                    weekly=policy.weekly,
                    monthly=policy.monthly,
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
            else:
                row.daily = policy.daily
                row.weekly = policy.weekly
                row.monthly = policy.monthly
                row.updated_at = now
            session.commit()

    def get_or_default(self, user_id: str) -> dict[str, int]:
        p = self.get(user_id)
        if p is None:
            return dict(DEFAULT_RETENTION)
        return p.as_dict()

    def clear(self, user_id: str) -> bool:
        with self._session_factory() as session:
            row = session.query(RetentionPolicyRow).filter_by(
                user_id=uuid.UUID(user_id)
            ).one_or_none()
            if row is None:
                return False
            session.delete(row)
            session.commit()
            return True

    def list_all(self) -> list[UserRetentionPolicy]:
        with self._session_factory() as session:
            rows = session.query(RetentionPolicyRow).all()
            return [
                UserRetentionPolicy(
                    user_id=str(row.user_id),
                    daily=row.daily,
                    weekly=row.weekly,
                    monthly=row.monthly,
                )
                for row in rows
            ]


# ---------------------------------------------------------------------------
# Factory update
# ---------------------------------------------------------------------------

def get_retention_store_factory(
    force_inmemory: bool = False,
) -> Any:
    """Return the retention policy store for this install.

    - DATABASE_URL set + not force_inmemory → Postgres
    - otherwise → in-memory

    v5.5.0: replaces the v5.4.0 get_retention_store()
    singleton with this factory. The existing call sites
    are updated to use the factory.
    """
    import os
    if not force_inmemory and os.environ.get("DATABASE_URL"):
        return PostgresRetentionPolicyStore(_make_session_factory())
    # Fall back to the in-memory store
    from app.services.backup_user_policy import (
        InMemoryRetentionPolicyStore,
    )
    return InMemoryRetentionPolicyStore()


def _make_session_factory() -> Any:
    import os
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        raise ValueError("DATABASE_URL is set but empty")
    engine = create_engine(db_url, future=True)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    return Session
