"""HTTP endpoint for OAuth client registration (v5.4.0).

- GET  /api/oauth/{service_id}/register/instructions
      → for manual services, returns the step-by-step
        instructions; for dynamic services, returns
        {"method": "dynamic", "registration_url": "..."}
- POST /api/oauth/{service_id}/register
      → for dynamic services, runs the RFC 7591 dance
        and writes the (client_id, client_secret) to
        os.environ + .env
      → for manual services, records the user-provided
        (client_id, client_secret) and writes to env
- POST /api/oauth/{service_id}/register/manual
      → manual override endpoint for the user to paste
        a (client_id, client_secret) they registered
        themselves
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException

from app.services.oauth_dynamic_registration import (
    OAuthRegistrationError,
    OAuthRegistrationFailedError,
    OAuthRegistrationUnsupportedError,
    RECORD,
    REGISTRATION_METADATA,
    get_manual_instructions,
    get_registration_method,
    record_manual_registration,
    register_dynamic,
    write_client_to_env,
)


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/oauth", tags=["oauth"])


# ---------------------------------------------------------------------------
# GET /api/oauth/{service_id}/register/instructions
# ---------------------------------------------------------------------------

@router.get("/{service_id}/register/instructions")
def get_register_instructions(service_id: str) -> dict[str, Any]:
    """Return the registration instructions / metadata
    for a service. Used by the settings page to know
    whether to show a "Register automatically" button
    (dynamic) or a "Manual setup" accordion (manual)."""
    try:
        method = get_registration_method(service_id)
    except OAuthRegistrationUnsupportedError as e:
        raise HTTPException(status_code=404, detail=str(e))
    out: dict[str, Any] = {"service_id": service_id, "method": method}
    if method == "manual":
        out["instructions"] = get_manual_instructions(service_id)
    elif method == "dynamic":
        meta = REGISTRATION_METADATA[service_id]
        out["registration_url"] = meta["registration_url"]
    return out


# ---------------------------------------------------------------------------
# POST /api/oauth/{service_id}/register
# ---------------------------------------------------------------------------

@router.post("/{service_id}/register")
def trigger_register(
    service_id: str,
    *,
    redirect_uri: str = "http://localhost:8000/api/oauth/{service_id}/callback",
    client_name: str = "Digital Twin Butler",
) -> dict[str, Any]:
    """Trigger registration. For dynamic services, runs
    the RFC 7591 dance. For manual services, returns
    the instructions + 400 (the user needs to come
    back via /register/manual)."""
    try:
        method = get_registration_method(service_id)
    except OAuthRegistrationUnsupportedError as e:
        raise HTTPException(status_code=404, detail=str(e))
    if method == "manual":
        raise HTTPException(
            status_code=400,
            detail=(
                f"Service {service_id!r} requires manual registration. "
                f"GET /api/oauth/{service_id}/register/instructions "
                f"for the steps."
            ),
        )
    # Build the redirect URI (substitute the service_id)
    actual_redirect_uri = redirect_uri.format(service_id=service_id)
    try:
        client = register_dynamic(
            service_id=service_id,
            redirect_uri=actual_redirect_uri,
            client_name=client_name,
        )
    except OAuthRegistrationFailedError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except OAuthRegistrationError as e:
        raise HTTPException(status_code=500, detail=str(e))
    # Write the client to env (in-process + .env)
    write_client_to_env(client)
    # Return the public-facing result (NO client_secret in
    # the response — the user already has it via the .env
    # write; never return secrets over HTTP)
    return {
        "service_id": client.service_id,
        "client_id": client.client_id,
        "client_id_preview": (
            client.client_id[:8] + "..."
            if len(client.client_id) > 8
            else client.client_id
        ),
        "registered_at": client.registered_at,
        "expires_at": client.expires_at,
        "method": client.method,
        "client_secret_written_to_env": bool(client.client_secret),
    }


# ---------------------------------------------------------------------------
# POST /api/oauth/{service_id}/register/manual
# ---------------------------------------------------------------------------

@router.post("/{service_id}/register/manual")
def trigger_register_manual(
    service_id: str,
    client_id: str = "",
    client_secret: str | None = None,
) -> dict[str, Any]:
    """Record a manually-registered client. The user
    follows the manual steps, gets a (client_id,
    client_secret) from the provider, and pastes them
    here. The butler writes them to .env."""
    if not client_id:
        raise HTTPException(
            status_code=400,
            detail="client_id is required",
        )
    try:
        client = record_manual_registration(
            service_id=service_id,
            client_id=client_id,
            client_secret=client_secret,
        )
    except OAuthRegistrationUnsupportedError as e:
        raise HTTPException(status_code=404, detail=str(e))
    write_client_to_env(client)
    return {
        "service_id": client.service_id,
        "client_id": client.client_id,
        "registered_at": client.registered_at,
        "method": client.method,
        "client_secret_written_to_env": bool(client.client_secret),
    }
