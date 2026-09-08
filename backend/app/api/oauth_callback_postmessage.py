"""HTTP endpoint for the OAuth callback to notify the
register tab via postMessage (v5.7.0, v5.8.0 update).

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

v5.8.0 makes the event store pluggable: in-memory
for local-first installs, Postgres for multi-instance.
The factory in app.services.callback_event_store_postgres
chooses based on DATABASE_URL.

This module adds:
- A GET /api/oauth/{service}/callback-completed endpoint
  that the register tab can poll every 500ms

Hard rules (enforced + tested):
1. The store is per-user + per-service (a Spotify
   callback doesn't trigger a Strava callback signal)
2. Events expire after 60 seconds (don't leak stale
   signals)
3. The store is process-local (in-memory) or
   multi-instance-safe (Postgres with SELECT FOR UPDATE)
4. The endpoint is idempotent — polling it again
   returns the same result for the same event
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/oauth", tags=["oauth"])


# ---------------------------------------------------------------------------
# Event store (v5.8.0: factory-based)
# ---------------------------------------------------------------------------

# Re-export for backward compatibility with v5.7.0 tests
from app.services.callback_event_store_postgres import (
    CallbackEvent,
    InMemoryCallbackEventStore,
    PostgresCallbackEventStore,
    get_callback_event_store,
    reset_callback_event_store,
    EVENT_TTL_SECONDS,
)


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
