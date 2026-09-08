"""HTTP endpoints for OAuth token refresh (v5.6.0).

- POST /api/oauth/{service_id}/refresh-now  → force a
  refresh right now (for the settings page button)
- GET  /api/oauth/{service_id}/refresh-status → return
  the credential's expiry time + last refresh attempt
- GET  /api/oauth/refresh-log → return the recent
  refresh log (for the settings page audit panel)
"""
from __future__ import annotations

import logging
import time
from typing import Any

from fastapi import APIRouter, HTTPException


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/oauth", tags=["oauth"])


# ---------------------------------------------------------------------------
# POST /api/oauth/{service_id}/refresh-now
# ---------------------------------------------------------------------------

@router.post("/{service_id}/refresh-now")
def trigger_refresh_now(
    service_id: str,
    user_id: str = "default",
) -> dict[str, Any]:
    """Force a token refresh. Used by the settings page
    'Refresh now' button when the user wants to verify
    the connection is fresh."""
    from app.services.credentials_vault import get_credentials_store
    from app.services.oauth_token_refresh import (
        TokenRefreshError,
        maybe_refresh_credential,
        get_refresh_log,
    )
    from app.services.backup_vault_key import get_backup_encryption_key
    from compliance.integrations import get_integration

    spec = get_integration(service_id)
    if spec is None:
        raise HTTPException(status_code=404, detail="Unknown service")
    if not spec.uses_oauth:
        raise HTTPException(
            status_code=400,
            detail=f"Service {service_id} does not use OAuth",
        )
    store = get_credentials_store(user_id=user_id)
    # Find the active credential for this service
    credentials = store.list_active_credentials(user_id)
    matches = [c for c in credentials if c.service_id == service_id]
    if not matches:
        raise HTTPException(
            status_code=404,
            detail=f"No active credential for {service_id}",
        )
    cred = matches[0]
    # Get the master key (we don't have a way to get the
    # master key from the vault directly; the user_id
    # is the lookup key)
    from app.services.credentials_vault import (
        InMemoryCredentialStore,
    )
    if hasattr(store, "_store") and isinstance(store._store, InMemoryCredentialStore):
        master_key = store._store._master_keys.get(user_id, "")
    else:
        # Postgres path — fetch the master key from
        # user_preferences (similar pattern)
        master_key = store.ensure_master_key(user_id)
    if not master_key:
        raise HTTPException(
            status_code=500,
            detail="Could not fetch master key for refresh",
        )
    # The encrypted_value isn't directly returned by
    # list_active_credentials; we need to get it
    # through a different path. For v5.6.0, we add a
    # method to the store. For now, fall back to
    # reading via the vault's internal _credentials.
    if hasattr(store, "_store"):
        enc = store._store._credentials.get(cred.id)
        encrypted_value = enc.encrypted_value if enc else None
    else:
        encrypted_value = None
    if encrypted_value is None:
        raise HTTPException(
            status_code=500,
            detail="Could not fetch encrypted value for refresh",
        )
    # Try the refresh
    log = get_refresh_log()
    try:
        envelope, refreshed, new_enc = maybe_refresh_credential(
            user_id=user_id,
            service_id=service_id,
            credential_id=cred.id,
            encrypted_value=encrypted_value,
            master_key=master_key,
            force=True,
        )
    except TokenRefreshError as e:
        log.record(user_id, service_id, cred.id, success=False, error=str(e))
        raise HTTPException(status_code=502, detail=str(e))
    # Store the new envelope
    if refreshed:
        # We can't directly update via the vault's high-
        # level save; we need to revoke the old + save
        # the new. For v5.6.0, we revoke + save.
        store.revoke_credential(cred.id, user_id)
        # Re-encrypt the new envelope (it's already
        # encrypted; the vault's save takes the
        # encrypted bytes directly)
        from app.services.credentials_vault import (
            InMemoryCredentialStore,
        )
        if hasattr(store, "_store") and isinstance(store._store, InMemoryCredentialStore):
            # We need to add a method to store an already-
            # encrypted value. For v5.6.0, fall back to
            # encrypting the plaintext (it'll be encrypted
            # again with a fresh envelope).
            from app.services.oauth_token_refresh import (
                serialize_envelope,
            )
            from app.services.credentials_vault import (
                encrypt_for_storage,
            )
            plaintext = serialize_envelope(envelope).decode("utf-8")
            new_enc = encrypt_for_storage(plaintext, master_key)
            store.save_credential(
                user_id=user_id,
                service_id=service_id,
                encrypted_value=new_enc,
                label="oauth",
            )
        else:
            # Postgres path
            from app.services.oauth_token_refresh import (
                serialize_envelope,
            )
            from app.services.credentials_vault import (
                encrypt_for_storage,
            )
            plaintext = serialize_envelope(envelope).decode("utf-8")
            new_enc = encrypt_for_storage(plaintext, master_key)
            store.save_credential(
                user_id=user_id,
                service_id=service_id,
                encrypted_value=new_enc,
                label="oauth",
            )
        log.record(user_id, service_id, cred.id, success=True)
    return {
        "service_id": service_id,
        "refreshed": refreshed,
        "expires_at": envelope.expires_at,
        "expires_in_seconds": (
            int(envelope.expires_at - time.time())
            if envelope.expires_at else None
        ),
    }


# ---------------------------------------------------------------------------
# GET /api/oauth/{service_id}/refresh-status
# ---------------------------------------------------------------------------

@router.get("/{service_id}/refresh-status")
def get_refresh_status(
    service_id: str,
    user_id: str = "default",
) -> dict[str, Any]:
    """Return the credential's expiry time + last
    refresh attempt from the log."""
    from app.services.oauth_token_refresh import (
        get_refresh_log,
        parse_envelope,
    )
    from app.services.credentials_vault import get_credentials_store
    from app.services.backup_vault_key import get_backup_encryption_key

    log = get_refresh_log()
    recent = log.list_for_service(service_id, n=1)
    last_refresh = recent[0] if recent else None
    # Get the credential's current expiry
    store = get_credentials_store(user_id=user_id)
    creds = [
        c for c in store.list_active_credentials(user_id)
        if c.service_id == service_id
    ]
    if not creds:
        raise HTTPException(
            status_code=404,
            detail=f"No active credential for {service_id}",
        )
    cred = creds[0]
    # Get the encrypted value
    from app.services.credentials_vault import InMemoryCredentialStore
    encrypted_value = None
    if hasattr(store, "_store") and isinstance(store._store, InMemoryCredentialStore):
        enc = store._store._credentials.get(cred.id)
        encrypted_value = enc.encrypted_value if enc else None
    expires_at = None
    if encrypted_value is not None:
        try:
            master_key = store.ensure_master_key(user_id)
            envelope = parse_envelope(encrypted_value, master_key)
            expires_at = envelope.expires_at
        except Exception:
            pass
    return {
        "service_id": service_id,
        "credential_id": cred.id,
        "expires_at": expires_at,
        "last_refresh": {
            "refreshed_at": last_refresh.refreshed_at,
            "success": last_refresh.success,
            "error": last_refresh.error,
        } if last_refresh else None,
    }


# ---------------------------------------------------------------------------
# GET /api/oauth/refresh-log
# ---------------------------------------------------------------------------

@router.get("/refresh-log")
def get_refresh_log_endpoint(
    user_id: str = "default",
    service_id: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Return the recent refresh log."""
    from app.services.oauth_token_refresh import get_refresh_log
    log = get_refresh_log()
    if service_id is not None:
        entries = log.list_for_service(service_id, n=limit)
    else:
        entries = log.list_for_user(user_id, n=limit)
    return {
        "entries": [
            {
                "user_id": e.user_id,
                "service_id": e.service_id,
                "credential_id": e.credential_id,
                "refreshed_at": e.refreshed_at,
                "success": e.success,
                "error": e.error,
            }
            for e in entries
        ]
    }
