"""HTTP endpoint for the OAuth callback to notify the
register tab via postMessage (v5.7.0).

The v5.6.0 OAuthRegisterFlow polls /refresh-status
every 3s. The user opens the provider's authorize URL
in a new tab, approves, gets redirected to the butler's
callback endpoint, and the callback completes the
OAuth dance. The register tab doesn't know that the
callback tab has finished — it just keeps polling.

v5.7.0 ships a faster path: the callback endpoint
records a "callback_completed" event in a shared
store. The register tab can either:
1. Poll a /api/oauth/{service}/callback-completed
   endpoint, or
2. (preferred) Use a postMessage listener on the
   callback window's opener reference

This module adds:
- An in-memory store of recent callback completions
  (per user_id + service_id, expires after 60s)
- A GET /api/oauth/{service}/callback-completed endpoint
  that the register tab can poll every 500ms

Hard rules (enforced + tested):
1. The store is per-user + per-service (a Spotify
   callback doesn't trigger a Strava callback signal)
2. Events expire after 60 seconds (don't leak stale
   signals)
3. The store is process-local (multi-user installs
   need a Postgres-backed version, v5.7.1+)
4. The endpoint is idempotent — polling it again
   returns the same result for the same event
"""
from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, HTTPException


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/oauth", tags=["oauth"])


# ---------------------------------------------------------------------------
# Event store
# ---------------------------------------------------------------------------

EVENT_TTL_SECONDS: int = 60


@dataclass(frozen=True)
class CallbackEvent:
    user_id: str
    service_id: str
    completed_at: float  # epoch seconds
    event_id: str  # unique per event
    success: bool
    error: str | None


class InMemoryCallbackEventStore:
    """Process-local store of recent OAuth callback events.
    Used by the register tab to know when the callback
    tab has finished the dance.

    Events expire after EVENT_TTL_SECONDS to avoid
    stale signals.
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
        # If there's an existing event, replace it
        # (latest event wins)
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
            # Expired: drop + return None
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


_default_store: InMemoryCallbackEventStore | None = None


def get_callback_event_store() -> InMemoryCallbackEventStore:
    """Return the singleton event store."""
    global _default_store
    if _default_store is None:
        _default_store = InMemoryCallbackEventStore()
    return _default_store


def reset_callback_event_store() -> None:
    """Test helper: clear the singleton."""
    global _default_store
    _default_store = None


# ---------------------------------------------------------------------------
# Wire into the v5.2.0 callback endpoint
# ---------------------------------------------------------------------------

def record_callback_completion(
    user_id: str,
    service_id: str,
    *,
    success: bool = True,
    error: str | None = None,
) -> CallbackEvent:
    """Called by the v5.2.0 oauth_callback endpoint to
    notify the register tab that the dance is done.
    Returns the event."""
    return get_callback_event_store().record(
        user_id=user_id,
        service_id=service_id,
        success=success,
        error=error,
    )


# ---------------------------------------------------------------------------
# HTTP endpoint
# ---------------------------------------------------------------------------

@router.get("/{service_id}/callback-completed")
def get_callback_completed(
    service_id: str,
    user_id: str = "default",
) -> dict[str, Any]:
    """Return the latest callback event for this user +
    service. The register tab polls this every 500ms.

    Returns:
    - { completed: False } when no recent event
    - { completed: True, success, completed_at, event_id }
      when there is a recent event
    """
    event = get_callback_event_store().get(user_id, service_id)
    if event is None:
        return {
            "completed": False,
            "service_id": service_id,
            "user_id": user_id,
        }
    return {
        "completed": True,
        "service_id": service_id,
        "user_id": user_id,
        "event_id": event.event_id,
        "success": event.success,
        "error": event.error,
        "completed_at": event.completed_at,
    }
