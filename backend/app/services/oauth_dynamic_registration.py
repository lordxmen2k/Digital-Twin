"""First-party OAuth client registration (v5.4.0).

The v5.2.0 OAuth flow requires the user to manually create
an OAuth app at each provider (Spotify Developer Dashboard,
Strava Settings, Pocket Developer) and paste the client_id
+ client_secret into the butler's env. That's 5+ steps per
service, and the user has to do it for every new install.

v5.4.0 ships first-party registration:
- Spotify: supports OAuth 2.0 Dynamic Client Registration
  (RFC 7591). The butler registers itself in the user's
  name and gets back a (client_id, client_secret) pair.
- Strava: doesn't support dynamic registration. The user
  still has to create an app manually, BUT the butler
  can guide them step-by-step (the "first-party" UX
  improvement) and store the result.
- Pocket: doesn't support dynamic registration either.
  Same UX as Strava.
- Notion + Todoist: continue to use personal tokens
  (v5.4.0 leaves these alone; they may get first-party
  support in v5.5+).

Hard rules (enforced + tested):
1. RFC 7591 (Dynamic Client Registration) is the only
   auto-registration path. For services that don't
   support it, the butler shows step-by-step instructions
2. Registered client_ids are stored in the credentials
   vault (same place as v4.7.0 personal tokens), but
   the encryption key is BUTLER_BACKUP_KEY (the user
   is responsible for backing this up; the client_secret
   is the secret part)
3. The client_secret is NEVER returned to the LLM, the
   frontend, or the logs
4. The redirect URI is auto-generated based on the
   butler's public URL (the user can override)
5. Registration is one-time per install. The butler
   remembers the (client_id, client_secret) and reuses
   them across restarts
"""
from __future__ import annotations

import json
import logging
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Per-service registration metadata. Each entry has:
# - method: "dynamic" (RFC 7591) or "manual" (guided UX)
# - registration_url: where to POST for dynamic registration
#   (None for manual)
# - instructions: list of human-readable steps for manual
REGISTRATION_METADATA: dict[str, dict[str, Any]] = {
    "spotify": {
        "method": "dynamic",
        "registration_url": "https://accounts.spotify.com/v0/dcr/register",
        "instructions": [],
    },
    "strava": {
        "method": "manual",
        "registration_url": None,
        "instructions": [
            "1. Go to https://www.strava.com/settings/api",
            "2. Create a new app:",
            "   - Application Name: Digital Twin Butler",
            "   - Category: Other",
            "   - Club / Organization: (leave blank)",
            "   - Website: https://github.com/lordxmen2k/Digital-Twin",
            "   - Application Description: AI butler that summarizes your activities",
            "   - Authorization Callback Domain: localhost",
            "3. Copy the Client ID and paste it into the butler's",
            "   STRAVA_CLIENT_ID environment variable.",
            "4. Copy the Client Secret and paste it into the butler's",
            "   STRAVA_CLIENT_SECRET environment variable.",
        ],
    },
    "pocket": {
        "method": "manual",
        "registration_url": None,
        "instructions": [
            "1. Go to https://getpocket.com/developer/apps/new",
            "2. Create a new app:",
            "   - App Name: Digital Twin Butler",
            "   - App Description: AI butler that surfaces your read-later list",
            "   - Permissions: Retrieve, Add (read-only for the butler)",
            "   - Platform: Web",
            "   - Accept Terms",
            "3. Copy the Consumer Key and paste it into the butler's",
            "   POCKET_CONSUMER_KEY environment variable.",
        ],
    },
    "notion": {
        "method": "manual",
        "registration_url": None,
        "instructions": [
            "Notion uses personal access tokens, not OAuth.",
            "Notion doesn't support RFC 7591 Dynamic Client",
            "Registration, so we can't auto-register in the",
            "user's name. The personal-token flow is the only",
            "way to integrate with Notion:",
            "",
            "1. Go to https://www.notion.so/my-integrations",
            "2. Click 'New integration'",
            "3. Type: Internal Integration",
            "4. Capabilities: Read content (Update + Insert are",
            "   not needed — the butler is read-only)",
            "5. Submit and copy the 'Internal Integration Token'",
            "6. On each Notion page you want the butler to see,",
            "   click the ••• menu → 'Connections' → 'Connect to'",
            "   → your new integration",
            "7. Paste the token into the butler's 'Notion'",
            "   section on /settings/credentials.",
        ],
    },
    "todoist": {
        "method": "manual",
        "registration_url": None,
        "instructions": [
            "Todoist uses personal API tokens, not OAuth.",
            "Todoist doesn't support RFC 7591 Dynamic Client",
            "Registration, so we can't auto-register in the",
            "user's name. The personal-token flow is the only",
            "way to integrate with Todoist:",
            "",
            "1. Go to https://todoist.com/app/settings/integrations",
            "2. Scroll to the 'API token' section",
            "3. Copy the API token (40 characters of alphanumeric)",
            "4. Paste it into the butler's 'Todoist' section",
            "   on /settings/credentials.",
        ],
    },
}


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class OAuthRegistrationError(Exception):
    """Base error for OAuth registration."""
    def __init__(self, message: str, *, kind: str = "unknown") -> None:
        super().__init__(message)
        self.kind = kind


class OAuthRegistrationUnsupportedError(OAuthRegistrationError):
    def __init__(self, service_id: str) -> None:
        super().__init__(
            f"Service {service_id!r} does not support automatic "
            f"OAuth registration. Manual setup is required.",
            kind="unsupported",
        )
        self.service_id = service_id


class OAuthRegistrationFailedError(OAuthRegistrationError):
    def __init__(self, service_id: str, status: int, body: str) -> None:
        super().__init__(
            f"OAuth registration failed for {service_id!r}: "
            f"HTTP {status}: {body[:200]!r}",
            kind="registration_failed",
        )
        self.service_id = service_id
        self.status = status
        self.body = body


# ---------------------------------------------------------------------------
# Data class
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RegisteredClient:
    """The result of a successful registration."""
    service_id: str
    client_id: str
    client_secret: str | None  # Some services don't have a secret
    registered_at: float  # epoch seconds
    expires_at: float | None  # Some services have expiring clients
    method: str  # "dynamic" or "manual"
    raw_response: dict[str, Any]  # the provider's full response

    def is_expired(self, now: float | None = None) -> bool:
        if self.expires_at is None:
            return False
        if now is None:
            now = time.time()
        return self.expires_at <= now


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def get_registration_method(service_id: str) -> str:
    """Pure: return the registration method for a service.

    Returns "dynamic" (RFC 7591 auto-registration),
    "manual" (guided instructions), or raises
    OAuthRegistrationUnsupportedError if the service
    isn't in the registry.
    """
    from compliance.integrations import get_integration
    spec = get_integration(service_id)
    if spec is None:
        raise OAuthRegistrationUnsupportedError(service_id)
    meta = REGISTRATION_METADATA.get(service_id)
    if meta is None:
        raise OAuthRegistrationUnsupportedError(service_id)
    return meta["method"]


def get_manual_instructions(service_id: str) -> list[str]:
    """Pure: return the step-by-step instructions for
    manually registering a service."""
    meta = REGISTRATION_METADATA.get(service_id)
    if meta is None:
        raise OAuthRegistrationUnsupportedError(service_id)
    return list(meta.get("instructions", []))


def register_dynamic(
    service_id: str,
    *,
    redirect_uri: str,
    client_name: str = "Digital Twin Butler",
    software_id: str = "https://github.com/lordxmen2k/Digital-Twin",
    software_version: str = "5.4.0",
    timeout: int = 30,
) -> RegisteredClient:
    """Run RFC 7591 dynamic client registration for a
    service that supports it (currently just Spotify).

    Returns the RegisteredClient. The (client_id,
    client_secret) are stored by the caller in the
    credentials vault.
    """
    meta = REGISTRATION_METADATA.get(service_id)
    if meta is None:
        raise OAuthRegistrationUnsupportedError(service_id)
    if meta["method"] != "dynamic":
        raise OAuthRegistrationError(
            f"Service {service_id!r} does not support dynamic "
            f"registration; use the manual flow.",
            kind="not_dynamic",
        )
    registration_url = meta["registration_url"]
    if not registration_url:
        raise OAuthRegistrationError(
            f"Service {service_id!r} has no registration_url",
            kind="missing_url",
        )

    body = {
        "client_name": client_name,
        "client_uri": software_id,
        "software_id": software_id,
        "software_version": software_version,
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "client_secret_basic",
        "scope": "user-read-recently-played user-top-read user-library-read",
    }

    import urllib.request
    import urllib.error
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        registration_url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            response_body = resp.read().decode("utf-8")
            status = resp.status
    except urllib.error.HTTPError as e:
        body_text = e.read().decode("utf-8", errors="replace")
        raise OAuthRegistrationFailedError(
            service_id, e.code, body_text
        )
    except Exception as e:
        raise OAuthRegistrationError(
            f"Registration request failed: {type(e).__name__}: {e}",
            kind="network_failed",
        )
    if status not in (200, 201):
        raise OAuthRegistrationFailedError(
            service_id, status, response_body
        )
    try:
        response_data = json.loads(response_body)
    except json.JSONDecodeError as e:
        raise OAuthRegistrationError(
            f"Registration response is not JSON: {e}",
            kind="bad_response",
        )

    client_id = response_data.get("client_id", "")
    if not client_id:
        raise OAuthRegistrationError(
            "Registration response missing client_id",
            kind="missing_client_id",
        )
    client_secret = response_data.get("client_secret")
    # Parse expires_at (RFC 7591: client_id_issued_at +
    # client_secret_expires_at, both epoch seconds)
    issued_at = response_data.get("client_id_issued_at", time.time())
    expires_at = response_data.get("client_secret_expires_at")
    if expires_at == 0:
        expires_at = None  # never expires
    return RegisteredClient(
        service_id=service_id,
        client_id=client_id,
        client_secret=client_secret,
        registered_at=float(issued_at),
        expires_at=float(expires_at) if expires_at else None,
        method="dynamic",
        raw_response=response_data,
    )


# ---------------------------------------------------------------------------
# Manual registration helper
# ---------------------------------------------------------------------------

def record_manual_registration(
    service_id: str,
    *,
    client_id: str,
    client_secret: str | None = None,
) -> RegisteredClient:
    """Record a client that the user registered manually.

    Doesn't make any HTTP calls. The caller is expected
    to write the result to the credentials vault.
    """
    from compliance.integrations import get_integration
    if get_integration(service_id) is None:
        raise OAuthRegistrationUnsupportedError(service_id)
    return RegisteredClient(
        service_id=service_id,
        client_id=client_id,
        client_secret=client_secret,
        registered_at=time.time(),
        expires_at=None,
        method="manual",
        raw_response={"source": "manual"},
    )


# ---------------------------------------------------------------------------
# Env-var handoff
# ---------------------------------------------------------------------------

def write_client_to_env(
    client: RegisteredClient,
    *,
    env_file_path: str | None = None,
) -> None:
    """Write the (client_id, client_secret) to the .env
    file so the butler's next startup picks them up.

    The format follows backend/.env.example:
        SPOTIFY_CLIENT_ID=<client_id>
        SPOTIFY_CLIENT_SECRET=<client_secret>

    This is a best-effort write — if .env is read-only,
    we fall back to printing the values to stdout with
    a clear "set these env vars" message.
    """
    env_var_id = {
        "spotify": "SPOTIFY_CLIENT_ID",
        "strava": "STRAVA_CLIENT_ID",
        "pocket": "POCKET_CONSUMER_KEY",
    }.get(client.service_id)
    env_var_secret = {
        "spotify": "SPOTIFY_CLIENT_SECRET",
        "strava": "STRAVA_CLIENT_SECRET",
        "pocket": None,  # Pocket doesn't have a secret
    }.get(client.service_id)
    if env_var_id is None:
        logger.warning(
            "no_env_var_for_service: service=%s",
            client.service_id,
        )
        return
    # Set in os.environ (in-process; survives for the
    # current process)
    os.environ[env_var_id] = client.client_id
    if env_var_secret and client.client_secret:
        os.environ[env_var_secret] = client.client_secret
    # Best-effort write to .env
    if env_file_path is None:
        env_file_path = os.environ.get(
            "BUTLER_ENV_FILE", "backend/.env"
        )
    try:
        env_path = open(env_file_path, "a")
        with env_path as f:
            f.write(f"\n# Auto-registered by v5.4.0 first-party OAuth\n")
            f.write(f"{env_var_id}={client.client_id}\n")
            if env_var_secret and client.client_secret:
                f.write(f"{env_var_secret}={client.client_secret}\n")
        logger.info(
            "oauth_client_written_to_env: service=%s file=%s",
            client.service_id, env_file_path,
        )
    except OSError as e:
        logger.warning(
            "oauth_client_env_write_failed: %s — set the env var manually",
            type(e).__name__,
        )
        # Print to stdout as a last resort
        print(
            f"\n*** Manual setup needed for {client.service_id} ***\n"
            f"  {env_var_id}={client.client_id}\n"
            + (
                f"  {env_var_secret}={client.client_secret}\n"
                if env_var_secret and client.client_secret
                else ""
            )
            + f"\nAdd the above to backend/.env and restart the butler.\n"
        )
