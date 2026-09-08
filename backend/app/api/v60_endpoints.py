"""HTTP endpoints for v6.0 (share mode + dashboard +
user list).

Routes:
- GET /api/dashboard
- GET /api/shares
- POST /api/shares
- DELETE /api/shares/{share_id}
- GET /api/shares/{share_id}
- POST /api/shares/{share_id}/access (records an
  access; used by the friend-facing endpoint)
- GET /api/users
- GET /api/users/{user_id}
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel


logger = logging.getLogger(__name__)

# Two routers: one for /api/dashboard and /api/users,
# one for /api/shares (mounted separately so the
# friend-facing access can be at /share/{share_id})
dashboard_router = APIRouter(prefix="/api", tags=["dashboard"])
shares_router = APIRouter(prefix="/api/shares", tags=["shares"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class CreateShareRequest(BaseModel):
    owner_user_id: str
    share_type: str
    shared_with_email: str | None = None
    label: str | None = None
    expires_in_days: int = 30


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@dashboard_router.get("/dashboard")
def get_dashboard(user_id: str = "default") -> dict[str, Any]:
    from app.services.user_dashboard import get_dashboard
    summary = get_dashboard(user_id)
    return summary.as_dict()


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

@dashboard_router.get("/users")
def list_users() -> dict[str, Any]:
    """List all known users. v6.0: single-user installs
    return [{id: "default", email: null}]. Multi-user
    installs return the actual users."""
    from app.services.user_dashboard import get_dashboard
    # v6.0: best-effort — return at least the default
    # user
    default_summary = get_dashboard("default")
    return {
        "users": [{
            "id": "default",
            "email": None,
            "is_primary": True,
            "active_credentials":
                default_summary.active_credentials,
            "facts_count": default_summary.facts_count,
        }],
    }


# ---------------------------------------------------------------------------
# Shares
# ---------------------------------------------------------------------------

@shares_router.get("")
def list_shares(owner_user_id: str) -> dict[str, Any]:
    from app.services.share_mode import get_share_store
    store = get_share_store()
    shares = store.list_for_owner(owner_user_id)
    return {
        "shares": [s.as_dict() for s in shares],
    }


@shares_router.post("")
def create_share(payload: CreateShareRequest) -> dict[str, Any]:
    from app.services.share_mode import (
        get_share_store, ShareType, ShareError,
    )
    try:
        stype = ShareType(payload.share_type)
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail={
                "kind": "invalid_type",
                "message": f"unknown share type: "
                f"{payload.share_type!r}",
            },
        ) from e
    store = get_share_store()
    try:
        share = store.create(
            owner_user_id=payload.owner_user_id,
            share_type=stype,
            shared_with_email=payload.shared_with_email,
            label=payload.label,
            expires_in_days=payload.expires_in_days,
        )
    except ShareError as e:
        raise HTTPException(
            status_code=400,
            detail={"kind": e.kind, "message": str(e)},
        ) from e
    return share.as_dict()


@shares_router.get("/{share_id}")
def get_share(share_id: str) -> dict[str, Any]:
    from app.services.share_mode import get_share_store
    store = get_share_store()
    share = store.get(share_id)
    if share is None:
        raise HTTPException(
            status_code=404,
            detail={"kind": "not_found"},
        )
    return share.as_dict()


@shares_router.delete("/{share_id}")
def revoke_share(
    share_id: str, owner_user_id: str,
) -> dict[str, Any]:
    from app.services.share_mode import get_share_store
    store = get_share_store()
    ok = store.revoke(share_id, owner_user_id)
    if not ok:
        raise HTTPException(
            status_code=404,
            detail={"kind": "not_found"},
        )
    return {"ok": True, "share_id": share_id, "revoked": True}


@shares_router.post("/{share_id}/access")
def access_share(share_id: str) -> dict[str, Any]:
    """Record an access to the share. Used by the
    friend-facing endpoint at /share/{share_id}."""
    from app.services.share_mode import (
        get_share_store, ShareError,
    )
    store = get_share_store()
    try:
        share = store.access(share_id)
    except ShareError as e:
        raise HTTPException(
            status_code=404 if e.kind == "not_found" else 410,
            detail={"kind": e.kind, "message": str(e)},
        ) from e
    return {
        "ok": True,
        "owner_user_id": share.owner_user_id,
        "share_type": share.share_type.value,
        "access_count": share.access_count,
    }
