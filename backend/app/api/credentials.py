"""Credentials HTTP API (v4.7.0).

GET    /api/integrations/available     — list supported services (no
                                          secrets, just display + scope)
GET    /api/credentials                — list user's active connections
                                          (service_id + label + timestamps
                                          only — NEVER the token)
POST   /api/credentials                — store a new connection
                                          (encrypts with user's master key)
DELETE /api/credentials/{id}          — soft-revoke a connection

The butler talks about "connections" and "keys", not "credentials"
or "API keys" in any user-facing copy. See CONNECTION_COPY in
credentials_vault.py.

The credentials page is at /settings/credentials and the chat
orchestrator calls CredentialsVault.fetch_for_runner() directly
when a skill needs the token for an outbound API call.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import User
from app.db.session import get_db
from app.services.credentials_vault import (
    CONNECTION_COPY,
    CredentialsError,
    CredentialsInvalidServiceError,
    CredentialsNotFoundError,
    CredentialsVault,
    InMemoryCredentialStore,
    StoredCredential,
)
from compliance.integrations import (
    INTEGRATION_REGISTRY,
    get_integration,
    is_valid_service_id,
    list_service_ids,
)


logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/api",
    tags=["credentials"],
)


# ---------------------------------------------------------------------------
# Per-request vault access
# ---------------------------------------------------------------------------
#
# The vault uses an in-memory store for v4.7.0 (the butler runs
# locally on the user's machine; there is no remote DB to attack).
# The store is keyed by user_id so multi-user installs are safe.
#
# In v4.8.0+ this can be swapped for a Postgres-backed store
# (see credentials_vault.CredentialStore Protocol).

_INMEMORY_STORES: dict[str, InMemoryCredentialStore] = {}


def _get_vault_for_user(user_id: str) -> CredentialsVault:
    """Return the vault for a given user. Creates a fresh
    in-memory store on first access."""
    if user_id not in _INMEMORY_STORES:
        _INMEMORY_STORES[user_id] = InMemoryCredentialStore()
    return CredentialsVault(_INMEMORY_STORES[user_id])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class IntegrationAvailableOut(BaseModel):
    service_id: str
    display_name: str
    key_format_hint: str
    scope_description: str
    max_calls_per_invocation: int


class ConnectionOut(BaseModel):
    id: str
    service_id: str
    label: str | None
    created_at: datetime
    last_used_at: datetime | None
    # We NEVER return the encrypted_value, the master key, or
    # any decryptable form of the token.


class ConnectionCreateIn(BaseModel):
    service_id: str = Field(..., min_length=1, max_length=40)
    label: str | None = Field(None, max_length=120)
    # The plaintext token. The vault encrypts this in memory
    # and discards the plaintext. It is NEVER logged.
    token: str = Field(..., min_length=1, max_length=4096)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/integrations/available", response_model=list[IntegrationAvailableOut])
async def list_available_integrations(
    current_user: User = Depends(get_current_user_from_access_token),
) -> list[IntegrationAvailableOut]:
    """List all supported services. The user picks one to connect.
    Returns display name, scope, and key format hint — NO URLs
    that leak API endpoints, NO secrets."""
    return [
        IntegrationAvailableOut(
            service_id=spec.service_id,
            display_name=spec.display_name,
            key_format_hint=spec.key_format_hint,
            scope_description=spec.scope_description,
            max_calls_per_invocation=spec.max_calls_per_invocation,
        )
        for spec in INTEGRATION_REGISTRY
    ]


@router.get("/credentials", response_model=list[ConnectionOut])
async def list_user_credentials(
    current_user: User = Depends(get_current_user_from_access_token),
) -> list[ConnectionOut]:
    """List the user's active connections. Returns service_id,
    label, timestamps — NEVER the token."""
    vault = _get_vault_for_user(str(current_user.id))
    creds = vault.list_active(str(current_user.id))
    return [
        ConnectionOut(
            id=c.id,
            service_id=c.service_id,
            label=c.label,
            created_at=c.created_at,
            last_used_at=c.last_used_at,
        )
        for c in creds
    ]


@router.post("/credentials", response_model=ConnectionOut, status_code=201)
async def create_credential(
    body: ConnectionCreateIn,
    current_user: User = Depends(get_current_user_from_access_token),
) -> ConnectionOut:
    """Store a new connection. The token is encrypted in memory
    and the plaintext is discarded immediately.

    If a credential already exists for this (user, service), it
    is soft-revoked first (so we don't end up with two active
    rows for the same service)."""
    if not is_valid_service_id(body.service_id):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unknown service {body.service_id!r}. "
                f"Pick one of: {', '.join(list_service_ids())}."
            ),
        )
    vault = _get_vault_for_user(str(current_user.id))
    try:
        cid = vault.save(
            user_id=str(current_user.id),
            service_id=body.service_id,
            plaintext_token=body.token,
            label=body.label,
        )
    except CredentialsInvalidServiceError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except CredentialsError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # Re-fetch to return the StoredCredential view (we never
    # return the encrypted_value, so this is safe)
    creds = vault.list_active(str(current_user.id))
    new_cred = next((c for c in creds if c.id == cid), None)
    if new_cred is None:
        raise HTTPException(status_code=500, detail="save returned no credential")
    return ConnectionOut(
        id=new_cred.id,
        service_id=new_cred.service_id,
        label=new_cred.label,
        created_at=new_cred.created_at,
        last_used_at=new_cred.last_used_at,
    )


@router.delete("/credentials/{credential_id}", status_code=204)
async def revoke_credential(
    credential_id: str,
    current_user: User = Depends(get_current_user_from_access_token),
) -> None:
    """Soft-revoke a connection. The credential stays in the DB
    (so the user can audit their history) but the runner will
    refuse to use it."""
    vault = _get_vault_for_user(str(current_user.id))
    ok = vault.revoke(credential_id, str(current_user.id))
    if not ok:
        raise HTTPException(
            status_code=404,
            detail="connection not found or already disconnected",
        )


# Note: there is NO GET /api/credentials/{id} endpoint by design.
# We never let the user re-view their own key. If they lost it,
# they paste a new one. The "Disconnect" button is the only
# operation on a saved connection after the initial save.
