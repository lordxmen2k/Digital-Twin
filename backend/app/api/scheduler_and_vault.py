"""HTTP endpoints for the v5.7.0 token refresh scheduler
+ vault key rotation.

Routes:
- GET /api/oauth/scheduler/stats
- POST /api/oauth/scheduler/start
- POST /api/oauth/scheduler/stop
- POST /api/oauth/scheduler/sweep-now
- POST /api/vault/rotate-key
- POST /api/vault/rotate-key (dry-run)
- GET /api/vault/rotate-key/dry-run

All endpoints are user-scoped (default user = "default").
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["oauth-scheduler", "vault"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class StartSchedulerRequest(BaseModel):
    user_id: str = "default"


class StopSchedulerRequest(BaseModel):
    user_id: str = "default"


class SweepNowRequest(BaseModel):
    user_id: str = "default"


class RotateKeyRequest(BaseModel):
    user_id: str = "default"
    new_key: str | None = None
    dry_run: bool = False


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _user_id_or_default(user_id: str | None) -> str:
    return user_id if user_id else "default"


# ---------------------------------------------------------------------------
# Scheduler endpoints
# ---------------------------------------------------------------------------

@router.get("/oauth/scheduler/stats")
def get_scheduler_stats() -> dict[str, Any]:
    """Return the current scheduler's stats."""
    from app.services.token_refresh_scheduler import (
        get_token_refresh_scheduler,
    )
    scheduler = get_token_refresh_scheduler()
    return scheduler.stats.as_dict()


@router.post("/oauth/scheduler/start")
def start_scheduler(
    payload: StartSchedulerRequest | None = None,
) -> dict[str, Any]:
    """Start the background token refresh scheduler."""
    from app.services.token_refresh_scheduler import (
        get_token_refresh_scheduler,
        InMemoryRefreshTargetProvider,
    )
    scheduler = get_token_refresh_scheduler()
    if scheduler.is_running():
        raise HTTPException(
            status_code=409,
            detail={
                "kind": "already_running",
                "message": "scheduler is already running",
            },
        )
    provider = InMemoryRefreshTargetProvider()
    scheduler.start(target_provider=provider)
    return {
        "ok": True,
        "stats": scheduler.stats.as_dict(),
    }


@router.post("/oauth/scheduler/stop")
def stop_scheduler(
    payload: StopSchedulerRequest | None = None,
) -> dict[str, Any]:
    """Stop the background token refresh scheduler."""
    from app.services.token_refresh_scheduler import (
        get_token_refresh_scheduler,
    )
    scheduler = get_token_refresh_scheduler()
    if not scheduler.is_running():
        raise HTTPException(
            status_code=409,
            detail={
                "kind": "not_running",
                "message": "scheduler is not running",
            },
        )
    stopped = scheduler.stop()
    return {
        "ok": stopped,
        "stats": scheduler.stats.as_dict(),
    }


@router.post("/oauth/scheduler/sweep-now")
def sweep_now(
    payload: SweepNowRequest | None = None,
) -> dict[str, Any]:
    """Run a single sweep synchronously. Returns the
    number of credentials refreshed."""
    from app.services.token_refresh_scheduler import (
        get_token_refresh_scheduler,
        InMemoryRefreshTargetProvider,
    )
    scheduler = get_token_refresh_scheduler()
    provider = InMemoryRefreshTargetProvider()
    refreshed = scheduler.sweep_once(provider)
    return {
        "ok": True,
        "refreshed": refreshed,
        "stats": scheduler.stats.as_dict(),
    }


# ---------------------------------------------------------------------------
# Vault key rotation endpoints
# ---------------------------------------------------------------------------

@router.post("/vault/rotate-key")
def rotate_key(payload: RotateKeyRequest) -> dict[str, Any]:
    """Rotate the master key for a user. Re-encrypts
    every credential with the new key.

    Body:
    - user_id: the user to rotate (default: "default")
    - new_key: optional new key (generates one if not
      provided)
    - dry_run: if True, validate but don't commit

    Response:
    - rotated: count of credentials rotated
    - failed: count of credentials that failed
    - new_key: the new key (only in non-dry-run mode;
      the user must set this as BUTLER_MASTER_KEY)
    - dry_run: boolean
    """
    from app.services.vault_key_rotation import (
        rotate_user_key,
        VaultKeyRotationError,
    )
    user_id = _user_id_or_default(payload.user_id)
    try:
        result = rotate_user_key(
            user_id=user_id,
            dry_run=payload.dry_run,
            new_key=payload.new_key,
        )
    except VaultKeyRotationError as e:
        raise HTTPException(
            status_code=400,
            detail={"kind": e.kind, "message": str(e)},
        ) from e
    response: dict[str, Any] = result.as_dict()
    # Only return the new key when not dry-run. The user
    # must persist it to BUTLER_MASTER_KEY themselves.
    if not payload.dry_run:
        response["new_key"] = result.new_key
        response["action_required"] = (
            "Set BUTLER_MASTER_KEY to the value of new_key "
            "in your environment, then restart the butler."
        )
    return response


@router.get("/vault/rotate-key/dry-run")
def rotate_key_dry_run(user_id: str = "default") -> dict[str, Any]:
    """Dry-run the key rotation. Returns the same shape
    as POST /api/vault/rotate-key, but doesn't commit
    the change and doesn't return the new key."""
    from app.services.vault_key_rotation import (
        rotate_user_key,
        VaultKeyRotationError,
    )
    try:
        result = rotate_user_key(
            user_id=user_id,
            dry_run=True,
        )
    except VaultKeyRotationError as e:
        raise HTTPException(
            status_code=400,
            detail={"kind": e.kind, "message": str(e)},
        ) from e
    return result.as_dict()
