"""OAuth HTTP endpoints (v5.2.0).

Exposes the click-to-connect flow for the 3 OAuth services:
- POST /api/oauth/{service_id}/start  → returns the
  authorize URL the user should be redirected to
- GET  /api/oauth/{service_id}/callback → the OAuth
  provider redirects the user here with ?code=...&state=...
- DELETE /api/oauth/{service_id}/disconnect → revokes the
  stored access token (same as the v4.7.0 DELETE
  /api/credentials/{service_id})

The state token + code verifier (Spotify) are stored
server-side in the OAuthStateStore. The PKCE verifier
never leaves the backend.

The access token returned by the service is encrypted
with the user's master key (same Fernet vault as v4.7.0)
and stored in the credentials vault. The butler never
sends the access token to the LLM, the frontend, or
the logs.
"""
from __future__ import annotations

import logging
import os
import secrets
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from app.services.oauth_flow import (
    InMemoryOAuthStateStore,
    OAuthError,
    OAuthServiceNotConfiguredError,
    OAuthStateInvalidError,
    OAuthStateMismatchError,
    OAuthTokenExchangeError,
    StateNotFoundError,
    authorize_url_for,
    build_authorize_url,
    consume_state,
    exchange_code_for_token,
    generate_pkce_verifier,
    generate_state_token,
    get_oauth_client_id,
    get_oauth_state_store,
    pkce_challenge_from_verifier,
    save_oauth_state,
)


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/oauth", tags=["oauth"])


# ---------------------------------------------------------------------------
# Service config: per-service client_id env var, token URL,
# authorize URL, scope
# ---------------------------------------------------------------------------

def _redirect_uri_for(request: Request, service_id: str) -> str:
    """Build the redirect_uri for the callback. The butler
    serves itself on the same origin; the user just gets
    redirected back to the backend.
    """
    base = str(request.base_url).rstrip("/")
    return f"{base}/api/oauth/{service_id}/callback"


# ---------------------------------------------------------------------------
# POST /api/oauth/{service_id}/start
# ---------------------------------------------------------------------------

@router.post("/{service_id}/start")
def oauth_start(
    service_id: str,
    request: Request,
    user_id: str = "default",
) -> dict[str, str]:
    """Start the OAuth flow for a service. Returns the
    authorize URL the user should be redirected to.

    The frontend will either:
    - Open the URL in a new tab
    - Redirect the current tab to the URL

    The state token + PKCE verifier (Spotify only) are
    stored in the OAuth state store.
    """
    from compliance.integrations import get_integration
    spec = get_integration(service_id)
    if spec is None:
        raise HTTPException(status_code=404, detail="Unknown service")
    if not spec.uses_oauth:
        raise HTTPException(
            status_code=400,
            detail=f"Service {service_id} does not use OAuth",
        )

    client_id = get_oauth_client_id(service_id)
    if not client_id:
        env_var_name = {
            "spotify": "SPOTIFY_CLIENT_ID",
            "strava": "STRAVA_CLIENT_ID",
            "pocket": "POCKET_CONSUMER_KEY",
        }.get(service_id, "?")
        raise HTTPException(
            status_code=503,
            detail=(
                f"OAuth client_id for {service_id} is not configured. "
                f"Set the {env_var_name} environment variable."
            ),
        )

    state_token = generate_state_token()
    code_verifier: str | None = None
    code_challenge: str | None = None
    if service_id == "spotify":
        code_verifier = generate_pkce_verifier()
        code_challenge = pkce_challenge_from_verifier(code_verifier)

    store = get_oauth_state_store()
    save_oauth_state(
        store,
        state_token=state_token,
        user_id=user_id,
        service_id=service_id,
        code_verifier=code_verifier,
        redirect_after=str(request.headers.get("referer", "/settings/credentials")),
    )

    redirect_uri = _redirect_uri_for(request, service_id)
    url = build_authorize_url(
        service_id=service_id,
        client_id=client_id,
        redirect_uri=redirect_uri,
        state_token=state_token,
        code_challenge=code_challenge,
    )
    return {"authorize_url": url, "state_token": state_token}


# ---------------------------------------------------------------------------
# GET /api/oauth/{service_id}/callback
# ---------------------------------------------------------------------------

@router.get("/{service_id}/callback")
def oauth_callback(
    service_id: str,
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    """OAuth provider redirects the user here. We exchange
    the code for an access token, encrypt it, and store it
    in the credentials vault. Then redirect back to the
    credentials page.
    """
    if error:
        logger.warning(
            "oauth_callback_error: service=%s error=%s",
            service_id, error,
        )
        return RedirectResponse(
            url=f"/settings/credentials?error={error}",
            status_code=302,
        )
    if not code or not state:
        raise HTTPException(
            status_code=400,
            detail="Missing code or state parameter",
        )

    store = get_oauth_state_store()
    oauth_state = consume_state(store, state)
    if oauth_state is None:
        return RedirectResponse(
            url="/settings/credentials?error=state_invalid",
            status_code=302,
        )
    if oauth_state.service_id != service_id:
        return RedirectResponse(
            url="/settings/credentials?error=state_mismatch",
            status_code=302,
        )

    try:
        access_token, refresh_token, expires_in = exchange_code_for_token(
            service_id=service_id,
            code=code,
            redirect_uri=_redirect_uri_for(request, service_id),
            code_verifier=oauth_state.code_verifier,
        )
    except OAuthTokenExchangeError as e:
        logger.warning(
            "oauth_token_exchange_failed: service=%s kind=%s",
            service_id, e.kind,
        )
        return RedirectResponse(
            url=f"/settings/credentials?error=token_exchange",
            status_code=302,
        )

    # Store in credentials vault
    _store_oauth_token(
        user_id=oauth_state.user_id,
        service_id=service_id,
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=expires_in,
    )

    return RedirectResponse(
        url=oauth_state.redirect_after or "/settings/credentials",
        status_code=302,
    )


# ---------------------------------------------------------------------------
# DELETE /api/oauth/{service_id}/disconnect
# ---------------------------------------------------------------------------

@router.delete("/{service_id}/disconnect")
def oauth_disconnect(
    service_id: str,
    user_id: str = "default",
) -> dict[str, bool]:
    """Disconnect (revoke) a service. Same as DELETE
    /api/credentials/{service_id}.
    """
    from app.services.credentials_vault import get_credentials_store
    store = get_credentials_store(user_id=user_id)
    creds = store.list_active_credentials(user_id)
    for c in creds:
        if c.service_id == service_id:
            store.revoke_credential(c.id, user_id)
    return {"revoked": True}


# ---------------------------------------------------------------------------
# Internal: store the OAuth token in the vault
# ---------------------------------------------------------------------------

def _store_oauth_token(
    *,
    user_id: str,
    service_id: str,
    access_token: str,
    refresh_token: str | None,
    expires_in: int | None,
) -> None:
    """Encrypt the access token and store it. Refresh
    token + expiry are stored as a single JSON envelope
    encrypted together (so they travel as one ciphertext).

    The token envelope format:
        {
            "access_token": "...",
            "refresh_token": "...",  # may be null
            "expires_at": 1234567890,  # epoch seconds, may be null
        }
    """
    import json
    import time
    from app.services.credentials_vault import get_credentials_store
    envelope = {
        "access_token": access_token,
        "refresh_token": refresh_token,
    }
    if expires_in is not None:
        envelope["expires_at"] = int(time.time()) + int(expires_in)
    payload = json.dumps(envelope, separators=(",", ":")).encode("utf-8")

    # Encrypt with the user's master key + write to the vault
    store = get_credentials_store(user_id=user_id)
    # The vault's save_credential takes encrypted_value (bytes)
    # + label (str). The label can be "oauth" so we know it
    # came from OAuth.
    master_key = store.ensure_master_key(user_id)
    from app.services.credentials_vault import encrypt_for_storage
    encrypted = encrypt_for_storage(payload.decode("utf-8"), master_key)
    store.save_credential(
        user_id=user_id,
        service_id=service_id,
        encrypted_value=encrypted,
        label="oauth",
    )
