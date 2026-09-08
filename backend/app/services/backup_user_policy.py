"""Per-user backup retention policy (v5.4.0).

The v5.3.0 backup retention is global: 7 daily + 4 weekly
+ 3 monthly for every user. Heavy users (people who chat
a lot, generate lots of facts, etc.) may want more.

v5.4.0 adds per-user retention overrides. The user can
configure their own retention on the /settings page
(sliders for "keep N daily, N weekly, N monthly"). The
override is stored in the same credentials vault /
preferences store as the rest of the user's settings.

Hard rules (enforced + tested):
1. The override is per-user, stored in the user's
   preferences
2. The override must be at least the global minimum
   (1 daily, 1 weekly, 1 monthly) and at most the global
   maximum (30 daily, 12 weekly, 12 monthly)
3. The backup module reads the override at prune time
4. The override is opt-in: if not set, the global
   defaults apply
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Defaults + bounds
# ---------------------------------------------------------------------------

# v5.3.0 defaults
DEFAULT_RETENTION: dict[str, int] = {
    "daily": 7,
    "weekly": 4,
    "monthly": 3,
}

# Per-user override bounds
MIN_RETENTION: dict[str, int] = {
    "daily": 1,
    "weekly": 1,
    "monthly": 1,
}
MAX_RETENTION: dict[str, int] = {
    "daily": 30,
    "weekly": 12,
    "monthly": 12,
}


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class RetentionPolicyError(Exception):
    def __init__(self, message: str, *, kind: str = "invalid") -> None:
        super().__init__(message)
        self.kind = kind


# ---------------------------------------------------------------------------
# Data class
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class UserRetentionPolicy:
    """One user's retention override."""
    user_id: str
    daily: int
    weekly: int
    monthly: int

    def as_dict(self) -> dict[str, int]:
        return {"daily": self.daily, "weekly": self.weekly, "monthly": self.monthly}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_value(bucket: str, value: Any) -> int:
    if not isinstance(value, int):
        raise RetentionPolicyError(
            f"{bucket} must be an integer (got {type(value).__name__})",
            kind="type",
        )
    if value < MIN_RETENTION[bucket]:
        raise RetentionPolicyError(
            f"{bucket} must be at least {MIN_RETENTION[bucket]} (got {value})",
            kind="below_min",
        )
    if value > MAX_RETENTION[bucket]:
        raise RetentionPolicyError(
            f"{bucket} must be at most {MAX_RETENTION[bucket]} (got {value})",
            kind="above_max",
        )
    return value


def validate_retention(retention: dict[str, Any]) -> dict[str, int]:
    """Pure: validate a retention dict. Returns the
    sanitized dict (with all three buckets present)."""
    if not isinstance(retention, dict):
        raise RetentionPolicyError(
            f"retention must be a dict (got {type(retention).__name__})",
            kind="type",
        )
    out: dict[str, int] = {}
    for bucket in ("daily", "weekly", "monthly"):
        v = retention.get(bucket, DEFAULT_RETENTION[bucket])
        out[bucket] = _validate_value(bucket, v)
    return out


# ---------------------------------------------------------------------------
# In-memory store (v5.4.0 default)
# ---------------------------------------------------------------------------

class InMemoryRetentionPolicyStore:
    """Per-user retention policy store. Process-local in
    v5.4.0. A Postgres-backed store ships in v5.4.1
    (same pattern as the other stores)."""

    def __init__(self) -> None:
        self._policies: dict[str, UserRetentionPolicy] = {}

    def get(self, user_id: str) -> UserRetentionPolicy | None:
        return self._policies.get(user_id)

    def set(self, policy: UserRetentionPolicy) -> None:
        self._policies[policy.user_id] = policy

    def get_or_default(self, user_id: str) -> dict[str, int]:
        p = self._policies.get(user_id)
        if p is None:
            return dict(DEFAULT_RETENTION)
        return p.as_dict()

    def clear(self, user_id: str) -> bool:
        return self._policies.pop(user_id, None) is not None

    def list_all(self) -> list[UserRetentionPolicy]:
        return list(self._policies.values())


_default_store: Any = None


def get_retention_store() -> Any:
    """Return the retention policy store for this install.

    v5.5.0: routes through get_retention_store_factory()
    so multi-user installs get the Postgres-backed store.
    The factory is cached in a process-local singleton.
    """
    global _default_store
    if _default_store is None:
        from app.services.retention_policy_postgres import (
            get_retention_store_factory,
        )
        _default_store = get_retention_store_factory()
    return _default_store


def reset_retention_store() -> None:
    """Test helper: clear the singleton so the next call
    re-runs the factory."""
    global _default_store
    _default_store = None


# ---------------------------------------------------------------------------
# Effective retention (per-user override OR global default)
# ---------------------------------------------------------------------------

def effective_retention(user_id: str | None = None) -> dict[str, int]:
    """Return the effective retention for a user.

    If user_id is None, returns the global default. If
    user_id has an override, returns that. Otherwise,
    returns the global default.
    """
    if user_id is None:
        return dict(DEFAULT_RETENTION)
    return get_retention_store().get_or_default(user_id)
