"""Postgres-backed fact store (v5.1).

Multi-user install support for the user_stated_facts table.
Same FactStore Protocol as InMemoryFactStore (drop-in
replacement). Used when DATABASE_URL is set.

The implementation mirrors the InMemoryFactStore but uses
SQLAlchemy + the user_stated_facts table (migration 0008).
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from app.services.user_stated_facts import FactStore, UserFact


logger = logging.getLogger(__name__)


class PostgresFactStore:
    """Postgres implementation of FactStore. Used when
    DATABASE_URL is set (multi-user install).

    v5.1 ships the structure; the actual DB connection is
    expected to be a SQLAlchemy session passed in by the
    chat orchestrator. Tests use a mock session.
    """

    def __init__(self, session_factory: Any) -> None:
        self._session_factory = session_factory

    def save(
        self,
        user_id: str,
        fact_key: str,
        fact_value: Any,
        fact_source: str = "user_stated",
        source_turn_id: uuid.UUID | None = None,
        expires_at: datetime | None = None,
    ) -> str:
        from sqlalchemy import select
        from app.services.credentials_vault_postgres import UserFactRow
        with self._session_factory() as session:
            existing = session.execute(
                select(UserFactRow).where(
                    UserFactRow.user_id == user_id,
                    UserFactRow.fact_key == fact_key,
                )
            ).one_or_none()
            if existing is not None:
                existing.fact_value = json.dumps(fact_value).encode("utf-8")
                existing.fact_source = fact_source
                existing.last_confirmed_at = datetime.now(timezone.utc)
                existing.expires_at = expires_at
                if source_turn_id is not None:
                    existing.source_turn_id = source_turn_id
                session.commit()
                return str(existing.id)
            row = UserFactRow(
                id=uuid.uuid4(),
                user_id=uuid.UUID(user_id),
                fact_key=fact_key,
                fact_value=json.dumps(fact_value).encode("utf-8"),
                fact_source=fact_source,
                source_turn_id=source_turn_id,
                created_at=datetime.now(timezone.utc),
                last_confirmed_at=datetime.now(timezone.utc),
                expires_at=expires_at,
            )
            session.add(row)
            session.commit()
            return str(row.id)

    def list_all(
        self,
        user_id: str,
        namespace: str | None = None,
    ) -> list[UserFact]:
        from sqlalchemy import select
        from app.services.credentials_vault_postgres import UserFactRow
        with self._session_factory() as session:
            q = select(UserFactRow).where(UserFactRow.user_id == user_id)
            if namespace is not None:
                q = q.where(UserFactRow.fact_key.likes(f"{namespace}.%"))
            rows = session.execute(q).scalars().all()
            return [self._to_user_fact(r) for r in rows]

    def get(
        self,
        user_id: str,
        fact_key: str,
    ) -> UserFact | None:
        from sqlalchemy import select
        from app.services.credentials_vault_postgres import UserFactRow
        with self._session_factory() as session:
            row = session.execute(
                select(UserFactRow).where(
                    UserFactRow.user_id == user_id,
                    UserFactRow.fact_key == fact_key,
                )
            ).one_or_none()
            if row is None:
                return None
            return self._to_user_fact(row)

    def delete(self, fact_id: str, user_id: str) -> bool:
        from sqlalchemy import select, delete
        from app.services.credentials_vault_postgres import UserFactRow
        with self._session_factory() as session:
            row = session.execute(
                select(UserFactRow).where(
                    UserFactRow.id == uuid.UUID(fact_id),
                    UserFactRow.user_id == user_id,
                )
            ).one_or_none()
            if row is None:
                return False
            session.delete(row)
            session.commit()
            return True

    def _to_user_fact(self, row: Any) -> UserFact:
        """Convert a UserFactRow to a UserFact."""
        fact_value = json.loads(row.fact_value.decode("utf-8"))
        return UserFact(
            fact_id=row.id,
            user_id=row.user_id,
            fact_key=row.fact_key,
            fact_value=fact_value,
            fact_source=row.fact_source,
            source_turn_id=row.source_turn_id,
            created_at=row.created_at,
            last_confirmed_at=row.last_confirmed_at,
            expires_at=row.expires_at,
        )
