"""HTTP endpoints for v5.9.0 (credential expiry +
credential export).

Routes:
- GET /api/credentials/expiry-policy
- PUT /api/credentials/expiry-policy
- POST /api/credentials/protect
- POST /api/credentials/unprotect
- POST /api/credentials/export
- POST /api/credentials/import

All endpoints are user-scoped (default user = "default").
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from pydantic import BaseModel


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/credentials", tags=["credentials"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class ExpiryPolicyRequest(BaseModel):
    user_id: str = "default"
    enabled: bool = False
    max_age_days: int = 90
    soon_warning_days: int = 7
    protect_recently_used_days: int = 1


class ProtectRequest(BaseModel):
    user_id: str = "default"
    credential_id: str


# ---------------------------------------------------------------------------
# Expiry policy
# ---------------------------------------------------------------------------

@router.get("/expiry-policy")
def get_expiry_policy(user_id: str = "default") -> dict[str, Any]:
    from app.services.credential_expiry import (
        get_expiry_policy_store,
    )
    store = get_expiry_policy_store()
    return store.get(user_id).as_dict()


@router.put("/expiry-policy")
def put_expiry_policy(
    payload: ExpiryPolicyRequest,
) -> dict[str, Any]:
    from app.services.credential_expiry import (
        get_expiry_policy_store, ExpiryPolicy,
    )
    store = get_expiry_policy_store()
    policy = ExpiryPolicy(
        user_id=payload.user_id,
        enabled=payload.enabled,
        max_age_days=payload.max_age_days,
        soon_warning_days=payload.soon_warning_days,
        protect_recently_used_days=(
            payload.protect_recently_used_days
        ),
    )
    store.set(policy)
    return policy.as_dict()


# ---------------------------------------------------------------------------
# Protect / unprotect
# ---------------------------------------------------------------------------

@router.post("/protect")
def protect(payload: ProtectRequest) -> dict[str, Any]:
    from app.services.credential_expiry import (
        protect_credential,
    )
    from app.services.credentials_vault import (
        get_credentials_store,
    )
    store = get_credentials_store(user_id=payload.user_id)
    ok = protect_credential(
        store, payload.user_id, payload.credential_id
    )
    if not ok:
        raise HTTPException(
            status_code=404,
            detail={
                "kind": "not_found",
                "message": "credential not found or already revoked",
            },
        )
    return {"ok": True, "credential_id": payload.credential_id}


@router.post("/unprotect")
def unprotect(payload: ProtectRequest) -> dict[str, Any]:
    from app.services.credential_expiry import (
        unprotect_credential,
    )
    from app.services.credentials_vault import (
        get_credentials_store,
    )
    store = get_credentials_store(user_id=payload.user_id)
    ok = unprotect_credential(
        store, payload.user_id, payload.credential_id
    )
    if not ok:
        raise HTTPException(
            status_code=404,
            detail={
                "kind": "not_found",
                "message": "credential not found",
            },
        )
    return {"ok": True, "credential_id": payload.credential_id}


# ---------------------------------------------------------------------------
# Export / import
# ---------------------------------------------------------------------------

class ExportRequest(BaseModel):
    user_id: str = "default"
    password: str
    iterations: int = 480000


@router.post("/export")
def export_credentials(payload: ExportRequest) -> dict[str, Any]:
    from app.services.credential_export import (
        export_credentials,
        CredentialExportError,
    )
    try:
        result = export_credentials(
            user_id=payload.user_id,
            password=payload.password,
            iterations=payload.iterations,
        )
    except CredentialExportError as e:
        raise HTTPException(
            status_code=400,
            detail={"kind": e.kind, "message": str(e)},
        ) from e
    # Return as a base64 string (JSON-friendly)
    import base64
    return {
        "ok": True,
        "filename": (
            f"butler-export-{payload.user_id}-"
            f"{int(__import__('time').time())}.dt-export"
        ),
        "data": base64.b64encode(result).decode("ascii"),
        "size_bytes": len(result),
    }


@router.post("/import")
def import_credentials(
    file: UploadFile = File(...),
    password: str = Form(...),
    user_id: str = Form(default="default"),
) -> dict[str, Any]:
    from app.services.credential_export import (
        import_credentials,
        CredentialExportError,
    )
    try:
        contents = file.file.read()
        imported = import_credentials(
            export_bytes=contents,
            password=password,
            user_id=user_id,
        )
    except CredentialExportError as e:
        raise HTTPException(
            status_code=400,
            detail={"kind": e.kind, "message": str(e)},
        ) from e
    return {
        "ok": True,
        "imported": imported,
        "user_id": user_id,
    }


# ---------------------------------------------------------------------------
# Sweep (admin)
# ---------------------------------------------------------------------------

class SweepRequest(BaseModel):
    user_id: str = "default"


@router.post("/sweep-expiry")
def sweep_expiry(payload: SweepRequest) -> dict[str, Any]:
    """Run a single sweep of the user's credentials.
    Used by the v5.7.0 scheduler."""
    from app.services.credential_expiry import (
        sweep_user_credentials,
    )
    result = sweep_user_credentials(payload.user_id)
    return result.as_dict()


# ---------------------------------------------------------------------------
# Namespaced cache (admin)
# ---------------------------------------------------------------------------

class CacheClearRequest(BaseModel):
    user_id: str = "default"
    namespace: str  # "facts" or "integrations"


@router.post("/cache/clear")
def clear_cache(payload: CacheClearRequest) -> dict[str, Any]:
    from app.services.namespaced_cache import (
        namespaced_facts,
        namespaced_integrations,
    )
    from app.services.shared_cache import get_shared_cache
    cache = get_shared_cache()
    if payload.namespace == "facts":
        ns = namespaced_facts(cache, payload.user_id)
    elif payload.namespace == "integrations":
        ns = namespaced_integrations(cache, payload.user_id)
    else:
        raise HTTPException(
            status_code=400,
            detail={"kind": "invalid_namespace"},
        )
    n = ns.clear_namespace()
    return {"ok": True, "cleared": n, "namespace": ns.namespace}
