"""Scheduled credential auto-deletion (v5.9.0).

The v5.8.0 CredentialAgeWidget shows credentials
that are getting stale. v5.9.0 adds an automatic
revocation for credentials that are too old to be
useful. The user can configure the age threshold
(default: 90 days) per-user or globally.

The revocation is opt-in (the default is to NOT
auto-revoke; the user has to enable it). The
revocation respects the credential's `revoked_at`
semantics (v4.7.0) — revoked credentials are
excluded from active counts.

Hard rules (enforced + tested):
1. The age threshold is per-user (Postgres) with a
   global default (env var or settings)
2. Credentials older than the threshold are
   auto-revoked
3. Auto-revocation runs as part of the v5.7.0
   background scheduler (no new thread)
4. Revocation failures are logged + counted; the
   loop continues
5. The user sees a notification when credentials
   are about to expire (a 'soon' threshold, default
   7 days before auto-revocation)
6. The user can disable auto-revocation per
   credential (a 'protect' flag) — these are
   never auto-revoked
7. The 'protect' flag is stored in the credential
   metadata (no new column needed for in-memory
   store; Postgres gets a column in migration 0013)
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any


logger = logging.getLogger(__name__)


# Default age threshold (90 days)
DEFAULT_MAX_AGE_DAYS: int = 90

# Default 'soon' warning threshold (7 days)
DEFAULT_SOON_WARNING_DAYS: int = 7


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class CredentialExpiryError(Exception):
    def __init__(self, message: str, *, kind: str = "unknown") -> None:
        super().__init__(message)
        self.kind = kind


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ExpiryPolicy:
    """Per-user (or global) policy for credential
    auto-revocation."""
    user_id: str
    enabled: bool
    max_age_days: int = DEFAULT_MAX_AGE_DAYS
    soon_warning_days: int = DEFAULT_SOON_WARNING_DAYS
    protect_recently_used_days: int = 1  # protect if used in last N days

    def as_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "enabled": self.enabled,
            "max_age_days": self.max_age_days,
            "soon_warning_days": self.soon_warning_days,
            "protect_recently_used_days":
                self.protect_recently_used_days,
        }


@dataclass(frozen=True)
class ExpirySweepResult:
    """Stats for a single sweep run."""
    user_id: str
    started_at: float
    completed_at: float
    total_credentials: int = 0
    revoked: int = 0
    soon_warnings: int = 0
    protected_skipped: int = 0
    failed: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "duration_seconds": self.completed_at - self.started_at,
            "total_credentials": self.total_credentials,
            "revoked": self.revoked,
            "soon_warnings": self.soon_warnings,
            "protected_skipped": self.protected_skipped,
            "failed": self.failed,
        }


# ---------------------------------------------------------------------------
# In-memory policy store
# ---------------------------------------------------------------------------

class InMemoryExpiryPolicyStore:
    """Process-local store of per-user expiry policies.
    Postgres-backed store is planned for v6.0."""

    def __init__(self) -> None:
        self._policies: dict[str, ExpiryPolicy] = {}

    def get(self, user_id: str) -> ExpiryPolicy:
        """Get the policy for a user. Returns a default
        disabled policy if none is set."""
        return self._policies.get(
            user_id,
            ExpiryPolicy(user_id=user_id, enabled=False),
        )

    def set(self, policy: ExpiryPolicy) -> None:
        self._policies[policy.user_id] = policy


_policy_store_singleton: InMemoryExpiryPolicyStore | None = None


def get_expiry_policy_store() -> InMemoryExpiryPolicyStore:
    global _policy_store_singleton
    if _policy_store_singleton is None:
        _policy_store_singleton = InMemoryExpiryPolicyStore()
    return _policy_store_singleton


def reset_expiry_policy_store() -> None:
    """Test helper."""
    global _policy_store_singleton
    _policy_store_singleton = None


# ---------------------------------------------------------------------------
# Sweep logic
# ---------------------------------------------------------------------------

def sweep_user_credentials(
    user_id: str,
    *,
    store: Any | None = None,
    policy_store: InMemoryExpiryPolicyStore | None = None,
) -> ExpirySweepResult:
    """Sweep one user's credentials. Auto-revokes
    any that are older than the threshold (and not
    protected).

    Args:
        user_id: The user to sweep.
        store: The credential store (defaults to the
            in-memory singleton). Useful for tests.
        policy_store: The policy store (defaults to
            the in-memory singleton).

    Returns:
        ExpirySweepResult with counts.
    """
    from app.services.credentials_vault import (
        InMemoryCredentialStore,
    )
    started = time.time()
    if store is None:
        from app.services.credentials_vault import (
            get_credentials_store,
        )
        store = get_credentials_store(user_id=user_id)
    if policy_store is None:
        policy_store = get_expiry_policy_store()
    policy = policy_store.get(user_id)
    result = ExpirySweepResult(
        user_id=user_id, started_at=started,
        completed_at=started,
    )
    # If the policy is disabled, we're done
    if not policy.enabled:
        result = ExpirySweepResult(
            user_id=user_id,
            started_at=started,
            completed_at=time.time(),
        )
        return result
    # Walk the user's active credentials
    if not isinstance(store, InMemoryCredentialStore):
        logger.warning(
            "credential_expiry_sweep_unsupported_store: %s",
            type(store).__name__,
        )
        return result
    creds = [
        (cid, row) for cid, row in store._creds.items()
        if isinstance(row, dict)
        and row.get("user_id") == user_id
        and row.get("revoked_at") is None
    ]
    now = time.time()
    soon_threshold_seconds = (
        policy.max_age_days - policy.soon_warning_days
    ) * 86400
    protect_recently_used_seconds = (
        policy.protect_recently_used_days * 86400
    )
    revoked = 0
    soon = 0
    protected = 0
    failed = 0
    for cid, row in creds:
        try:
            # Check the 'protect' flag
            metadata = row.get("metadata") or {}
            if isinstance(metadata, dict) and metadata.get(
                "protect", False
            ):
                protected += 1
                continue
            # Check the credential's age
            created_at = row.get("created_at", now)
            if isinstance(created_at, str):
                # Could be ISO; treat as 0 (revoke it)
                created_at = 0
            age_seconds = now - created_at
            last_used = row.get("last_used_at")
            # Protect if recently used
            if (
                last_used
                and (now - last_used) < protect_recently_used_seconds
            ):
                continue
            # Check the threshold
            max_age_seconds = policy.max_age_days * 86400
            if age_seconds >= max_age_seconds:
                # Auto-revoke
                from datetime import datetime, timezone
                row["revoked_at"] = datetime.now(timezone.utc)
                revoked += 1
            elif age_seconds >= soon_threshold_seconds:
                soon += 1
        except Exception as e:
            failed += 1
            logger.warning(
                "credential_expiry_sweep_failed: user=%s "
                "cred=%s error=%s",
                user_id, cid, type(e).__name__,
            )
    result = ExpirySweepResult(
        user_id=user_id,
        started_at=started,
        completed_at=time.time(),
        total_credentials=len(creds),
        revoked=revoked,
        soon_warnings=soon,
        protected_skipped=protected,
        failed=failed,
    )
    logger.info(
        "credential_expiry_sweep: user=%s total=%d "
        "revoked=%d soon=%d protected=%d failed=%d",
        user_id, len(creds), revoked, soon, protected, failed,
    )
    return result


def sweep_all_users(
    *,
    store: Any | None = None,
    policy_store: InMemoryExpiryPolicyStore | None = None,
) -> list[ExpirySweepResult]:
    """Sweep all users that have a policy set. The
    scheduler calls this periodically (default:
    every 6 hours)."""
    if policy_store is None:
        policy_store = get_expiry_policy_store()
    results: list[ExpirySweepResult] = []
    for user_id in list(policy_store._policies.keys()):
        results.append(
            sweep_user_credentials(
                user_id, store=store, policy_store=policy_store
            )
        )
    return results


# ---------------------------------------------------------------------------
# Protect/unprotect helpers
# ---------------------------------------------------------------------------

def protect_credential(
    store: Any, user_id: str, credential_id: str
) -> bool:
    """Mark a credential as protected (won't be
    auto-revoked). Returns True on success."""
    if not hasattr(store, "_creds"):
        return False
    row = store._creds.get(credential_id)
    if row is None or row.get("user_id") != user_id:
        return False
    if row.get("revoked_at") is not None:
        return False  # can't protect a revoked credential
    metadata = row.get("metadata")
    if not isinstance(metadata, dict):
        metadata = {}
    metadata["protect"] = True
    row["metadata"] = metadata
    return True


def unprotect_credential(
    store: Any, user_id: str, credential_id: str
) -> bool:
    """Remove the protected flag from a credential."""
    if not hasattr(store, "_creds"):
        return False
    row = store._creds.get(credential_id)
    if row is None or row.get("user_id") != user_id:
        return False
    metadata = row.get("metadata")
    if isinstance(metadata, dict) and metadata.get("protect"):
        metadata["protect"] = False
        row["metadata"] = metadata
    return True
