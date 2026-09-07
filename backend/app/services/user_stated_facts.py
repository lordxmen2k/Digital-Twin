"""user_stated_facts primitive (v5.0).

A "fact" is something the user has told the butler and wants
remembered. Facts are the storage layer that unlocks the rest
of the v5.0 reservoir scenarios WITHOUT requiring any external
API. The user reports the data; the butler helps them
track/plan/draft based on it.

Examples:
  "My electric bill is due on the 15th of every month"
    → {key: "bills.electric.due_day", value: 15}

  "Maria's birthday is March 4"
    → {key: "people.maria.birthday", value: "03-04"}

  "The laptop I just bought is returnable until Sept 30"
    → {key: "warranties.laptop.returns_until", value: "2026-09-30"}

  "We're going to Tokyo for 8 days in November"
    → {key: "trips.tokyo.depart_date", value: "2026-11-01"}
    → {key: "trips.tokyo.duration_days", value: 8}

The butler reads facts at scenario-trigger time and uses them
in the opening message. The user can review / delete any fact
at /settings/facts.

Hard rules (enforced + tested in test_user_stated_facts.py):
1. fact_key is namespaced with dots: "bills.electric.due_day"
2. fact_value is JSON-coercible: str, int, float, bool, None,
   or a list/dict of those. Other types rejected.
3. fact_source is one of: 'user_stated', 'learned_from_scenario',
   'imported'. Defaults to 'user_stated'.
4. expires_at is optional. When set, the fact is auto-pruned
   by the scheduler (or by get_facts() which filters).
5. The user can delete any of their own facts. The butler
   never deletes facts on the user's behalf.
6. Facts are NEVER shared with 3rd parties (no
   sensitive_domain: third-party-data even if a fact came
   from an integration — the fact is the user's own data).
7. fact_key is 1-100 chars; fact_value is 1-2000 chars when
   serialized to JSON.
"""
from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Final


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Hard rules
# ---------------------------------------------------------------------------

# fact_key format: namespace.subkey.subkey (e.g. "bills.electric.due_day")
FACT_KEY_PATTERN: Final[str] = r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+){0,4}$"
FACT_KEY_MAX_LEN: Final[int] = 100
FACT_VALUE_MAX_CHARS: Final[int] = 2000

VALID_FACT_SOURCES: Final[frozenset[str]] = frozenset({
    "user_stated",
    "learned_from_scenario",
    "imported",
})


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class UserFact:
    """One user-stated fact. The user owns these and can delete
    any of them at /settings/facts."""
    fact_id: uuid.UUID
    user_id: uuid.UUID
    fact_key: str
    fact_value: Any
    fact_source: str
    source_turn_id: uuid.UUID | None
    created_at: datetime
    last_confirmed_at: datetime
    expires_at: datetime | None


# ---------------------------------------------------------------------------
# Pure logic
# ---------------------------------------------------------------------------

import re

_FACT_KEY_RE: Final[re.Pattern[str]] = re.compile(FACT_KEY_PATTERN)


def is_valid_fact_key(key: str) -> bool:
    """Pure: is this a well-formed fact_key?
    Format: lowercase letter, then lowercase letters / digits /
    underscores, then 0-4 dot-separated subkeys (e.g.
    'bills.electric.due_day' or just 'favorite_color')."""
    if not isinstance(key, str):
        return False
    if len(key) > FACT_KEY_MAX_LEN:
        return False
    return bool(_FACT_KEY_RE.match(key))


def is_valid_fact_value(value: Any) -> bool:
    """Pure: is this a JSON-coercible fact_value?
    Accepts: None, bool, int, float, str, list, dict (where
    the list/dict contains only those types recursively).
    Rejects: bytes, set, custom objects, etc."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return True
    if isinstance(value, list):
        return all(is_valid_fact_value(item) for item in value)
    if isinstance(value, dict):
        return all(
            isinstance(k, str) and is_valid_fact_value(v)
            for k, v in value.items()
        )
    return False


def is_valid_fact_source(source: str) -> bool:
    """Pure: is this a known fact_source?"""
    return source in VALID_FACT_SOURCES


def validate_fact(
    fact_key: str,
    fact_value: Any,
    fact_source: str = "user_stated",
) -> str | None:
    """Pure: return an error message if the fact is invalid,
    else None. Used by the API and tests."""
    if not is_valid_fact_key(fact_key):
        return f"fact_key {fact_key!r} is malformed (expected namespace.subkey, lowercase, max {FACT_KEY_MAX_LEN} chars)"
    if not is_valid_fact_value(fact_value):
        return f"fact_value must be JSON-coercible (str, int, float, bool, None, or list/dict of those)"
    try:
        serialized = json.dumps(fact_value)
    except (TypeError, ValueError) as e:
        return f"fact_value is not JSON-serializable: {e}"
    if len(serialized) > FACT_VALUE_MAX_CHARS:
        return f"fact_value too long when serialized ({len(serialized)} chars, max {FACT_VALUE_MAX_CHARS})"
    if not is_valid_fact_source(fact_source):
        return f"fact_source {fact_source!r} is not in {sorted(VALID_FACT_SOURCES)}"
    return None


def is_fact_expired(
    fact: UserFact,
    now: datetime | None = None,
) -> bool:
    """Pure: has this fact expired? True if expires_at is set
    and in the past."""
    if fact.expires_at is None:
        return False
    if now is None:
        now = datetime.now(timezone.utc)
    return fact.expires_at < now


def filter_active(
    facts: list[UserFact],
    now: datetime | None = None,
) -> list[UserFact]:
    """Pure: filter out expired facts."""
    if now is None:
        now = datetime.now(timezone.utc)
    return [f for f in facts if not is_fact_expired(f, now=now)]


def render_fact_for_prompt(fact: UserFact) -> str:
    """Pure: render a fact as a single line for the LLM prompt.

    Example output:
      'bills.electric.due_day: 15 (user-stated 2 days ago)'

    Used by scenarios like bill-due-reminder that need to
    surface the fact's value in their opening message.
    """
    import json
    value_str = json.dumps(fact.fact_value, ensure_ascii=False)
    # Days ago
    if now := datetime.now(timezone.utc):
        delta = now - fact.last_confirmed_at
        days = delta.days
        if days == 0:
            time_str = "today"
        elif days == 1:
            time_str = "yesterday"
        else:
            time_str = f"{days} days ago"
    else:
        time_str = "recently"
    return f"{fact.fact_key}: {value_str} ({fact.fact_source.replace('_', '-')} {time_str})"


def group_facts_by_namespace(
    facts: list[UserFact],
) -> dict[str, list[UserFact]]:
    """Pure: group facts by their first namespace segment
    (the part before the first dot). Used by the
    /settings/facts page to organize the list.

    Example: 'bills.electric.due_day' → namespace 'bills'."""
    out: dict[str, list[UserFact]] = {}
    for f in facts:
        ns = f.fact_key.split(".")[0]
        out.setdefault(ns, []).append(f)
    return out


# ---------------------------------------------------------------------------
# Factory: get the right FactStore for this install
# ---------------------------------------------------------------------------

def get_facts_store(
    user_id: str | None = None,
    force_inmemory: bool = False,
) -> "FactStore":
    """Return the FactStore for this install.

    - If DATABASE_URL is set AND force_inmemory is False,
      returns a PostgresFactStore (multi-user install)
    - Otherwise, returns an InMemoryFactStore keyed by user_id
    """
    if not force_inmemory and _database_url_is_set():
        from app.services.user_stated_facts_postgres import (
            PostgresFactStore,
        )
        return PostgresFactStore(_make_session_factory())
    return InMemoryFactStore()


def _database_url_is_set() -> bool:
    """Pure: is DATABASE_URL set in the environment?"""
    import os
    return bool(os.environ.get("DATABASE_URL"))


def _make_session_factory() -> "Any":
    """Build a SQLAlchemy session factory for the Postgres store."""
    import os
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        raise ValueError("DATABASE_URL is set but empty")
    engine = create_engine(db_url, future=True)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    return Session


# ---------------------------------------------------------------------------
# Storage protocol + in-memory implementation
# ---------------------------------------------------------------------------

import secrets
from typing import Protocol


class FactStore(Protocol):
    """Storage backend for user facts. Production: Postgres.
    Tests + v5.0 dev: in-memory."""

    def save(
        self,
        user_id: str,
        fact_key: str,
        fact_value: Any,
        fact_source: str = "user_stated",
        source_turn_id: uuid.UUID | None = None,
        expires_at: datetime | None = None,
    ) -> str:
        """Insert or update. If (user_id, fact_key) already
        exists, update fact_value + last_confirmed_at. Returns
        the fact_id."""
        ...

    def list_all(
        self,
        user_id: str,
        namespace: str | None = None,
    ) -> list[UserFact]:
        """List all facts for a user. Optional namespace filter
        matches the first segment of fact_key (before the first
        dot)."""
        ...

    def get(
        self,
        user_id: str,
        fact_key: str,
    ) -> UserFact | None:
        """Get a specific fact by key. Used by reservoir
        scenarios at trigger time."""
        ...

    def delete(self, fact_id: str, user_id: str) -> bool:
        """Delete a fact. Returns True if a row was removed.
        The butler never calls this — only the user can
        delete facts."""
        ...


class InMemoryFactStore:
    """Pure-Python in-memory implementation of FactStore.
    Used in tests and as the v5.0 default for local dev
    installs (the butler runs on the user's own machine).

    Note: user_id is stored as a string here (we don't have
    a real User table). When building a UserFact, we use
    uuid.uuid5 with a stable namespace so the same user_id
    always produces the same UUID. This lets tests assert
    equality of facts across calls.
    """

    # Stable namespace UUID for converting user_id strings to UUIDs
    _USER_NS: Final[uuid.UUID] = uuid.UUID("00000000-0000-0000-0000-000000000001")

    @classmethod
    def _user_uuid(cls, user_id: str) -> uuid.UUID:
        return uuid.uuid5(cls._USER_NS, user_id)

    def __init__(self) -> None:
        # fact_id -> dict
        self._facts: dict[str, dict] = {}

    def save(
        self,
        user_id: str,
        fact_key: str,
        fact_value: Any,
        fact_source: str = "user_stated",
        source_turn_id: uuid.UUID | None = None,
        expires_at: datetime | None = None,
    ) -> str:
        # If (user_id, fact_key) exists, update
        for fid, row in self._facts.items():
            if row["user_id"] == user_id and row["fact_key"] == fact_key:
                row["fact_value"] = fact_value
                row["fact_source"] = fact_source
                row["last_confirmed_at"] = datetime.now(timezone.utc)
                row["expires_at"] = expires_at
                if source_turn_id is not None:
                    row["source_turn_id"] = source_turn_id
                return str(row["fact_id"])
        new_uuid = uuid.uuid4()
        self._facts[str(new_uuid)] = {
            "fact_id": new_uuid,
            "user_id": user_id,
            "fact_key": fact_key,
            "fact_value": fact_value,
            "fact_source": fact_source,
            "source_turn_id": source_turn_id,
            "created_at": datetime.now(timezone.utc),
            "last_confirmed_at": datetime.now(timezone.utc),
            "expires_at": expires_at,
        }
        return str(new_uuid)

    def _to_user_fact(self, row: dict) -> UserFact:
        return UserFact(
            fact_id=row["fact_id"],
            user_id=self._user_uuid(row["user_id"]),
            fact_key=row["fact_key"],
            fact_value=row["fact_value"],
            fact_source=row["fact_source"],
            source_turn_id=row["source_turn_id"],
            created_at=row["created_at"],
            last_confirmed_at=row["last_confirmed_at"],
            expires_at=row["expires_at"],
        )

    def list_all(
        self,
        user_id: str,
        namespace: str | None = None,
    ) -> list[UserFact]:
        out: list[UserFact] = []
        for row in self._facts.values():
            if row["user_id"] != user_id:
                continue
            if namespace is not None and not row["fact_key"].startswith(namespace + "."):
                continue
            out.append(self._to_user_fact(row))
        return out

    def get(
        self,
        user_id: str,
        fact_key: str,
    ) -> UserFact | None:
        for row in self._facts.values():
            if row["user_id"] == user_id and row["fact_key"] == fact_key:
                return self._to_user_fact(row)
        return None

    def delete(self, fact_id: str, user_id: str) -> bool:
        row = self._facts.get(fact_id)
        if row is None or row["user_id"] != user_id:
            return False
        del self._facts[fact_id]
        return True
