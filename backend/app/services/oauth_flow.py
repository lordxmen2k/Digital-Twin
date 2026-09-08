"""OAuth flow for the 3 services that need it (v5.2.0).

Spotify, Strava, and Pocket all require OAuth (no stable
personal access tokens). The v4.7.0 flow (user pastes a
token) still works for users who prefer it; v5.2.0 adds
the click-to-connect flow on top.

The flow:
1. User clicks "Connect Spotify" (or Strava or Pocket)
2. Backend generates a state token + PKCE verifier (Spotify)
   or request token (Pocket)
3. Backend redirects user to the service's authorize URL
4. User approves on the service's site
5. Service redirects back to /api/oauth/{service}/callback
   with the auth code
6. Backend exchanges the code for an access token
7. Backend stores the encrypted access token in the
   credentials vault (same place as v4.7.0 personal tokens)
8. User is redirected back to the /settings/credentials page

Hard rules (enforced + tested):
1. State tokens expire after 10 minutes
2. State tokens are single-use (consumed on callback)
3. State tokens are tied to (user_id, service_id)
4. The access token is encrypted at rest (Fernet) — same
   vault as v4.7.0
5. The refresh token (when provided) is also encrypted
6. Tokens are never logged, never returned to the client,
   never sent to the LLM
7. PKCE is used for Spotify (RFC 7636) — the verifier
   never leaves the backend except in the callback
8. Pocket uses the older request-token flow (no PKCE)
"""
from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# State token expiry (10 minutes — enough for the user to
# click through, not enough for an attacker to reuse)
STATE_EXPIRY_SECONDS: int = 600

# PKCE: code_verifier is 43-128 chars of [A-Z][a-z][0-9]-._~
# (we use 64 chars of base64url-encoded random bytes)
PKCE_VERIFIER_BYTES: int = 48  # produces 64 base64url chars


# ---------------------------------------------------------------------------
# State store (Protocol)
# ---------------------------------------------------------------------------

class OAuthStateStore(Protocol):
    """Protocol for OAuth state storage.

    In-memory is the v5.2.0 default. Postgres-backed store
    is in v5.2.1+ (multi-user install)."""

    def save_state(
        self,
        state_token: str,
        user_id: str,
        service_id: str,
        code_verifier: str | None = None,
        redirect_after: str | None = None,
    ) -> None:
        ...

    def consume_state(self, state_token: str) -> "OAuthState | None":
        ...

    def cleanup_expired(self) -> int:
        ...


# ---------------------------------------------------------------------------
# State data class
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OAuthState:
    state_token: str
    user_id: str
    service_id: str
    code_verifier: str | None  # PKCE (Spotify); None for Strava/Pocket
    redirect_after: str | None  # where to send the user after success
    created_at: float  # epoch seconds

    def is_expired(self, now: float | None = None) -> bool:
        if now is None:
            now = time.time()
        return (now - self.created_at) > STATE_EXPIRY_SECONDS


# ---------------------------------------------------------------------------
# In-memory state store
# ---------------------------------------------------------------------------

class InMemoryOAuthStateStore:
    """In-memory OAuth state store. v5.2.0 default.

    Process-local dict. The state tokens live until they
    expire (10 minutes) and are consumed on callback.
    """

    def __init__(self) -> None:
        self._states: dict[str, OAuthState] = {}

    def save_state(
        self,
        state_token: str,
        user_id: str,
        service_id: str,
        code_verifier: str | None = None,
        redirect_after: str | None = None,
    ) -> None:
        state = OAuthState(
            state_token=state_token,
            user_id=user_id,
            service_id=service_id,
            code_verifier=code_verifier,
            redirect_after=redirect_after,
            created_at=time.time(),
        )
        self._states[state_token] = state

    def consume_state(self, state_token: str) -> OAuthState | None:
        """Atomic get-and-delete. Returns None if the state
        doesn't exist, was already consumed, or is expired."""
        state = self._states.pop(state_token, None)
        if state is None:
            return None
        if state.is_expired():
            logger.warning(
                "oauth_state_expired: state_token=%s user_id=%s "
                "service_id=%s",
                state_token[:8] + "...",
                state.user_id,
                state.service_id,
            )
            return None
        return state

    def cleanup_expired(self) -> int:
        """Sweep expired state tokens. Returns the count of
        tokens removed. Call periodically (e.g. hourly) to
        keep the dict bounded."""
        now = time.time()
        expired = [
            k for k, s in self._states.items() if s.is_expired(now)
        ]
        for k in expired:
            del self._states[k]
        return len(expired)

    def __len__(self) -> int:
        return len(self._states)


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def get_oauth_state_store(
    force_inmemory: bool = False,
) -> OAuthStateStore:
    """Return the OAuth state store for this install.

    - If DATABASE_URL is set AND force_inmemory is False,
      returns a PostgresOAuthStateStore (multi-user install,
      survives restarts)
    - Otherwise, returns an InMemoryOAuthStateStore (v5.2.0
      default, process-local)
    """
    if not force_inmemory and _database_url_is_set():
        from app.services.oauth_state_postgres import (
            PostgresOAuthStateStore,
        )
        return PostgresOAuthStateStore(_make_session_factory())
    return InMemoryOAuthStateStore()


def _database_url_is_set() -> bool:
    """Pure: is DATABASE_URL set in the environment?

    Mirrors the v5.1.0 helpers in credentials_vault and
    user_stated_facts. Kept here too so oauth_flow is
    self-contained.
    """
    import os
    return bool(os.environ.get("DATABASE_URL"))


def _make_session_factory() -> "Any":
    """Build a SQLAlchemy session factory for the Postgres store."""
    import os
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        raise ValueError("DATABASE_URL is set but empty")
    engine = create_engine(db_url, future=True)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    return Session


# ---------------------------------------------------------------------------
# PKCE helpers (Spotify)
# ---------------------------------------------------------------------------

def generate_pkce_verifier() -> str:
    """Generate a PKCE code_verifier (RFC 7636).

    64 chars of base64url-encoded random bytes. The verifier
    is sent in the token exchange; the challenge (its
    SHA-256 hash) is sent in the authorize URL.
    """
    raw = secrets.token_bytes(PKCE_VERIFIER_BYTES)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def pkce_challenge_from_verifier(verifier: str) -> str:
    """Compute the PKCE code_challenge (S256 method) for
    a code_verifier.

    S256: base64url(sha256(verifier)) — the recommended
    method per RFC 7636.
    """
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


# ---------------------------------------------------------------------------
# State token
# ---------------------------------------------------------------------------

def generate_state_token() -> str:
    """Generate a random state token for the OAuth dance.

    32 bytes of randomness → 43 base64url chars. Used to
    prevent CSRF: the service echoes it back in the callback
    and we verify it matches what we sent.
    """
    return secrets.token_urlsafe(32)


# ---------------------------------------------------------------------------
# Authorize URL builder
# ---------------------------------------------------------------------------

def build_authorize_url(
    *,
    service_id: str,
    client_id: str,
    redirect_uri: str,
    state_token: str,
    code_challenge: str | None = None,
) -> str:
    """Pure: build the service's authorize URL.

    Spotify and Strava use standard OAuth 2.0 authorize URLs.
    Pocket uses an older request-token flow that's handled
    separately.
    """
    from urllib.parse import urlencode
    from compliance.integrations import get_integration
    spec = get_integration(service_id)
    if spec is None:
        raise ValueError(f"unknown service: {service_id}")
    if not spec.uses_oauth:
        raise ValueError(
            f"service {service_id} doesn't use OAuth"
        )
    if service_id == "pocket":
        # Pocket: handled separately
        raise ValueError(
            "Pocket uses pocket_authorize_step, not build_authorize_url"
        )

    params: dict[str, str] = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "state": state_token,
    }
    if spec.scope:
        params["scope"] = spec.scope
    if code_challenge is not None:
        # PKCE (Spotify)
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = "S256"

    return f"{spec.authorize_url}?{urlencode(params)}"


# Convenience alias used by the API layer
def authorize_url_for(
    *,
    service_id: str,
    client_id: str,
    redirect_uri: str,
    state_token: str,
    code_challenge: str | None = None,
) -> str:
    """Convenience wrapper around build_authorize_url()."""
    return build_authorize_url(
        service_id=service_id,
        client_id=client_id,
        redirect_uri=redirect_uri,
        state_token=state_token,
        code_challenge=code_challenge,
    )


# ---------------------------------------------------------------------------
# State save / consume (thin wrappers around the store)
# ---------------------------------------------------------------------------

def save_oauth_state(
    store: OAuthStateStore,
    *,
    state_token: str,
    user_id: str,
    service_id: str,
    code_verifier: str | None = None,
    redirect_after: str | None = None,
) -> None:
    """Save an OAuth state. Thin wrapper for ergonomics."""
    store.save_state(
        state_token=state_token,
        user_id=user_id,
        service_id=service_id,
        code_verifier=code_verifier,
        redirect_after=redirect_after,
    )


def consume_state(
    store: OAuthStateStore,
    state_token: str,
) -> OAuthState | None:
    """Atomically get-and-delete a state token. Returns
    None if the state doesn't exist or is expired."""
    return store.consume_state(state_token)


# ---------------------------------------------------------------------------
# Errors specific to state lookup
# ---------------------------------------------------------------------------

class StateNotFoundError(LookupError):
    def __init__(self) -> None:
        super().__init__("OAuth state not found")


# ---------------------------------------------------------------------------
# Token exchange (the impure part — needs HTTP)
# ---------------------------------------------------------------------------

def exchange_code_for_token(
    *,
    service_id: str,
    code: str,
    redirect_uri: str,
    code_verifier: str | None = None,
) -> tuple[str, str | None, int | None]:
    """Exchange the auth code for an access token.

    Returns: (access_token, refresh_token_or_None, expires_in_or_None)

    This is the only impure function in this module — it
    makes an HTTP POST to the service's token URL.

    Spotify: POST https://accounts.spotify.com/api/token
        Body: grant_type=authorization_code, code, redirect_uri,
              client_id, code_verifier
        Auth: Basic (client_id:client_secret) or POST body
    Strava: POST https://www.strava.com/oauth/token
        Body: same
    Pocket: GET https://getpocket.com/v3/oauth/request?...
        (then access token via second step)
    """
    import urllib.parse
    import urllib.request
    import json
    from compliance.integrations import get_integration
    spec = get_integration(service_id)
    if spec is None:
        raise OAuthTokenExchangeError(f"unknown service {service_id}")
    if not spec.uses_oauth:
        raise OAuthTokenExchangeError(
            f"service {service_id} doesn't use OAuth"
        )

    client_id = get_oauth_client_id(service_id)
    if not client_id:
        raise OAuthServiceNotConfiguredError(service_id)

    if service_id == "pocket":
        return _exchange_pocket(code=code, redirect_uri=redirect_uri)
    elif service_id == "spotify":
        return _exchange_spotify(
            code=code,
            redirect_uri=redirect_uri,
            code_verifier=code_verifier,
        )
    elif service_id == "strava":
        return _exchange_strava(
            code=code,
            redirect_uri=redirect_uri,
        )
    else:
        raise OAuthTokenExchangeError(
            f"unsupported OAuth service: {service_id}"
        )


def _exchange_spotify(
    *,
    code: str,
    redirect_uri: str,
    code_verifier: str | None,
) -> tuple[str, str | None, int | None]:
    """Spotify token exchange (POST)."""
    import urllib.parse
    import urllib.request
    import json
    data = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": get_oauth_client_id("spotify"),
    }).encode("ascii")
    if code_verifier:
        data += f"&code_verifier={urllib.parse.quote(code_verifier)}".encode("ascii")
    req = urllib.request.Request(
        "https://accounts.spotify.com/api/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    return _post_token_request(req, "spotify")


def _exchange_strava(
    *,
    code: str,
    redirect_uri: str,
) -> tuple[str, str | None, int | None]:
    """Strava token exchange (POST)."""
    import urllib.parse
    import urllib.request
    data = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": get_oauth_client_id("strava"),
    }).encode("ascii")
    req = urllib.request.Request(
        "https://www.strava.com/oauth/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    return _post_token_request(req, "strava")


def _exchange_pocket(
    *,
    code: str,
    redirect_uri: str,
) -> tuple[str, str | None, int | None]:
    """Pocket uses a 2-step flow:
    1. Get a request token
    2. Convert the request token to an access token

    For v5.2.0, the request token IS the access token
    (Pocket's "request token" survives after authorization
    and is used as the access token). This is the legacy
    Pocket flow.
    """
    import urllib.parse
    import urllib.request
    import json
    consumer_key = get_oauth_client_id("pocket")
    # Step 1: request token
    url = (
        f"https://getpocket.com/v3/oauth/request?"
        + urllib.parse.urlencode({
            "consumer_key": consumer_key,
            "redirect_uri": redirect_uri,
        })
    )
    req = urllib.request.Request(url, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("ascii")
    except Exception as e:
        raise OAuthTokenExchangeError(
            f"Pocket request-token call failed: {type(e).__name__}"
        )
    # Response is "code=XXXXX" (form-encoded, not JSON)
    code_param = urllib.parse.parse_qs(body).get("code", [None])[0]
    if not code_param:
        raise OAuthTokenExchangeError(
            f"Pocket returned no request token: {body[:200]!r}"
        )
    # Step 2: convert to access token
    url2 = (
        f"https://getpocket.com/v3/oauth/authorize?"
        + urllib.parse.urlencode({
            "consumer_key": consumer_key,
            "code": code_param,
        })
    )
    req2 = urllib.request.Request(url2, method="POST")
    try:
        with urllib.request.urlopen(req2, timeout=10) as resp:
            body2 = resp.read().decode("ascii")
    except Exception as e:
        raise OAuthTokenExchangeError(
            f"Pocket authorize call failed: {type(e).__name__}"
        )
    # Response is "access_token=XXXXX&username=YYYYY"
    parsed = urllib.parse.parse_qs(body2)
    access_token = parsed.get("access_token", [None])[0]
    if not access_token:
        raise OAuthTokenExchangeError(
            f"Pocket returned no access token: {body2[:200]!r}"
        )
    # Pocket tokens don't expire and don't have refresh tokens
    return access_token, None, None


def _post_token_request(
    req: Any,
    service_id: str,
) -> tuple[str, str | None, int | None]:
    """POST to the service's token URL and parse the response."""
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8")
    except Exception as e:
        raise OAuthTokenExchangeError(
            f"{service_id} token exchange failed: {type(e).__name__}"
        )
    try:
        data = json.loads(body)
    except json.JSONDecodeError as e:
        raise OAuthTokenExchangeError(
            f"{service_id} returned non-JSON: {body[:200]!r}"
        )
    if "access_token" not in data:
        raise OAuthTokenExchangeError(
            f"{service_id} response missing access_token: {body[:200]!r}"
        )
    return (
        data["access_token"],
        data.get("refresh_token"),
        data.get("expires_in"),
    )


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class OAuthError(Exception):
    """Base error for the OAuth flow."""
    def __init__(self, message: str, *, kind: str = "unknown") -> None:
        super().__init__(message)
        self.kind = kind


class OAuthStateInvalidError(OAuthError):
    def __init__(self, message: str = "OAuth state is invalid or expired") -> None:
        super().__init__(message, kind="state_invalid")


class OAuthStateMismatchError(OAuthError):
    def __init__(self, message: str = "OAuth state mismatch") -> None:
        super().__init__(message, kind="state_mismatch")


class OAuthTokenExchangeError(OAuthError):
    def __init__(self, message: str = "OAuth token exchange failed") -> None:
        super().__init__(message, kind="token_exchange")


class OAuthServiceNotConfiguredError(OAuthError):
    def __init__(self, service_id: str) -> None:
        super().__init__(
            f"OAuth is not configured for service {service_id!r} "
            f"(client_id is empty — set the env var)",
            kind="not_configured",
        )
        self.service_id = service_id


# ---------------------------------------------------------------------------
# Client ID lookup
# ---------------------------------------------------------------------------

def get_oauth_client_id(service_id: str) -> str:
    """Pure: read the OAuth client_id for a service from the
    environment. Returns "" if not set.

    The actual client_id is registered with each service
    (Spotify, Strava, Pocket) by the user / operator. For
    local-first single-user installs, the user pastes the
    client_id once during setup; the butler stores it as a
    user-level preference (not the credentials vault —
    client_id is public).
    """
    import os
    env_var = {
        "spotify": "SPOTIFY_CLIENT_ID",
        "strava": "STRAVA_CLIENT_ID",
        "pocket": "POCKET_CONSUMER_KEY",
    }.get(service_id, "")
    if not env_var:
        return ""
    return os.environ.get(env_var, "")
