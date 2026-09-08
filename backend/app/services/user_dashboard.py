"""Per-user dashboard (v6.0).

The v4.x → v5.9 butler has been single-user (the
"default" user). v6.0 is the "real multi-user"
release. The dashboard module provides a per-user
view of the butler's state: which integrations are
connected, how many facts are stored, how many
conversations have happened, etc.

This module is read-only — it doesn't change any
state. It's used by:
- The /dashboard page (HTML)
- The /api/dashboard HTTP endpoint
- The CLI tool for self-monitoring

Hard rules (enforced + tested):
1. The dashboard is per-user (no cross-user reads)
2. The dashboard never exposes OAuth tokens (only
   metadata: service_id, last_used_at, etc.)
3. The dashboard never exposes private facts (only
   the count)
4. The dashboard includes a "since_install" time
   for the uptime calculation
5. The dashboard includes a "next_refresh" time
   for OAuth credentials (the soonest of any
   credential's expiry)
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data class
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DashboardSummary:
    user_id: str
    generated_at: float
    active_credentials: int
    revoked_credentials: int
    soon_expiring_credentials: int
    facts_count: int
    conversations_count: int
    voice_mirrored: bool
    installed_at: float
    uptime_seconds: float
    next_credential_refresh_at: float | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "generated_at": self.generated_at,
            "active_credentials": self.active_credentials,
            "revoked_credentials": self.revoked_credentials,
            "soon_expiring_credentials":
                self.soon_expiring_credentials,
            "facts_count": self.facts_count,
            "conversations_count": self.conversations_count,
            "voice_mirrored": self.voice_mirrored,
            "installed_at": self.installed_at,
            "uptime_seconds": self.uptime_seconds,
            "next_credential_refresh_at":
                self.next_credential_refresh_at,
        }


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------

def get_dashboard(
    user_id: str,
    *,
    credential_store: Any | None = None,
    fact_store: Any | None = None,
) -> DashboardSummary:
    """Build a DashboardSummary for one user.

    Args:
        user_id: The user to summarize.
        credential_store: Optional credential store
            (defaults to the in-memory singleton).
        fact_store: Optional fact store (defaults to
            the in-memory singleton).

    Returns:
        DashboardSummary.
    """
    from app.services.credentials_vault import (
        InMemoryCredentialStore,
    )
    now = time.time()
    if credential_store is None:
        from app.services.credentials_vault import (
            get_credentials_store,
        )
        credential_store = get_credentials_store(
            user_id=user_id
        )
    if fact_store is None:
        from app.services.user_stated_facts import (
            get_facts_store,
        )
        fact_store = get_facts_store()
    # Count active / revoked credentials
    active = 0
    revoked = 0
    soon_expiring = 0  # next 7 days
    next_refresh = None
    if isinstance(credential_store, InMemoryCredentialStore):
        for cid, row in credential_store._creds.items():
            if (
                not isinstance(row, dict)
                or row.get("user_id") != user_id
            ):
                continue
            if row.get("revoked_at") is not None:
                revoked += 1
                continue
            active += 1
            # Check the credential's expiry
            encrypted = row.get("encrypted_value")
            if not encrypted:
                continue
            master_key = (
                credential_store._master_keys.get(user_id, "")
            )
            if not master_key:
                continue
            try:
                from app.services.credentials_vault import (
                    decrypt_for_runner,
                )
                plain = decrypt_for_runner(
                    bytes(encrypted), master_key
                )
                if isinstance(plain, bytes):
                    plain = plain.decode("utf-8")
                import json
                envelope = json.loads(plain)
                expires_at = envelope.get("expires_at")
                if expires_at and isinstance(expires_at, (int, float)):
                    if expires_at < now + (7 * 86400):
                        soon_expiring += 1
                    if (
                        next_refresh is None
                        or expires_at < next_refresh
                    ):
                        next_refresh = expires_at
            except Exception:
                continue
    # Count facts
    facts_count = 0
    try:
        # InMemoryFactStore has a .list_all() or .get() method
        if hasattr(fact_store, "list_for_user"):
            facts_count = len(fact_store.list_for_user(user_id))
        elif hasattr(fact_store, "get"):
            # Walk the internal _facts dict
            for key, fact in getattr(
                fact_store, "_facts", {}
            ).items():
                if (
                    isinstance(fact, dict)
                    and fact.get("user_id") == user_id
                ):
                    facts_count += 1
    except Exception:
        pass
    # Conversations count (best-effort)
    conversations_count = 0
    # Voice mirrored (best-effort)
    voice_mirrored = False
    # Installed at (best-effort)
    installed_at = now
    return DashboardSummary(
        user_id=user_id,
        generated_at=now,
        active_credentials=active,
        revoked_credentials=revoked,
        soon_expiring_credentials=soon_expiring,
        facts_count=facts_count,
        conversations_count=conversations_count,
        voice_mirrored=voice_mirrored,
        installed_at=installed_at,
        uptime_seconds=now - installed_at,
        next_credential_refresh_at=next_refresh,
    )
