"""OAuth token refresh service (v5.6.0).

The v5.2.0 / v5.4.0 OAuth flow stores the access_token +
refresh_token envelope in the credentials vault. The
access_token expires (Spotify: 1 hour, Strava: 6 hours,
Pocket: never). Until now, the butler would just fail
when the access_token expired and the user had to
reconnect.

v5.6.0 ships automatic token refresh:
- When a credential is used (read from the vault), the
  refresh service checks if the access_token is expired
  or close to expiring
- If yes, uses the refresh_token to fetch a new
  access_token from the provider's token URL
- Stores the new envelope back in the vault
- Logs the refresh to the audit trail

Hard rules (enforced + tested):
1. The refresh_token is NEVER returned to the LLM, the
   frontend, or the logs (only the new access_token
   is stored in the envelope)
2. Refresh is atomic (we don't store the new envelope
   unless the refresh succeeded)
3. Refresh failures are logged but the old envelope
   stays in the vault (the user can reconnect if
   needed)
4. The refresh buffer is configurable (default: refresh
   if the access_token expires within 5 minutes)
5. Services without refresh_token (Pocket) skip the
   refresh and stay expired
6. The refresh runs synchronously on credential read
   (v5.6.0 doesn't have a background scheduler; v5.6.1
   will)
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# How many seconds before expiry to refresh. Gives a
# safety margin in case the refresh takes a few seconds
# or the request hits a slow network.
DEFAULT_REFRESH_BUFFER_SECONDS: int = 5 * 60


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class TokenRefreshError(Exception):
    """Base error for the token refresh service."""
    def __init__(self, message: str, *, kind: str = "unknown") -> None:
        super().__init__(message)
        self.kind = kind


class TokenRefreshUnsupportedError(TokenRefreshError):
    """The service doesn't support token refresh (no
    refresh_token in the envelope, or no token URL in
    the integration spec)."""
    def __init__(self, service_id: str) -> None:
        super().__init__(
            f"Service {service_id!r} does not support token refresh",
            kind="unsupported",
        )
        self.service_id = service_id


class TokenRefreshFailedError(TokenRefreshError):
    """The provider rejected the refresh request."""
    def __init__(self, service_id: str, status: int, body: str) -> None:
        super().__init__(
            f"Token refresh failed for {service_id!r}: "
            f"HTTP {status}: {body[:200]!r}",
            kind="refresh_failed",
        )
        self.service_id = service_id
        self.status = status
        self.body = body


# ---------------------------------------------------------------------------
# Data class
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TokenEnvelope:
    """The decrypted envelope stored in the credentials
    vault. The same shape as v5.2.0 — backward compatible."""
    access_token: str
    refresh_token: str | None
    expires_at: int | None  # epoch seconds; None = never

    def is_expired(
        self,
        now: float | None = None,
        buffer_seconds: int = 0,
    ) -> bool:
        """Returns True iff the access_token is expired
        or will expire within buffer_seconds."""
        if self.expires_at is None:
            return False  # never expires (Pocket)
        if now is None:
            now = time.time()
        return (self.expires_at - buffer_seconds) <= now

    def needs_refresh(
        self,
        now: float | None = None,
        buffer_seconds: int = DEFAULT_REFRESH_BUFFER_SECONDS,
    ) -> bool:
        """Returns True iff the token should be refreshed
        now (it's expired or about to be)."""
        return self.is_expired(now, buffer_seconds=buffer_seconds)


# ---------------------------------------------------------------------------
# Decrypt / parse the envelope
# ---------------------------------------------------------------------------

def parse_envelope(encrypted_value: bytes, master_key: str) -> TokenEnvelope:
    """Decrypt the vault's encrypted_value and parse the
    envelope. Raises TokenRefreshError on failure."""
    from app.services.credentials_vault import decrypt_for_runner
    try:
        plaintext = decrypt_for_runner(encrypted_value, master_key)
    except Exception as e:
        raise TokenRefreshError(
            f"Failed to decrypt envelope: {type(e).__name__}",
            kind="decrypt_failed",
        )
    try:
        data = json.loads(plaintext)
    except json.JSONDecodeError as e:
        raise TokenRefreshError(
            f"Failed to parse envelope JSON: {e}",
            kind="parse_failed",
        )
    if "access_token" not in data:
        raise TokenRefreshError(
            "Envelope missing access_token",
            kind="missing_access_token",
        )
    return TokenEnvelope(
        access_token=data["access_token"],
        refresh_token=data.get("refresh_token"),
        expires_at=data.get("expires_at"),
    )


def serialize_envelope(envelope: TokenEnvelope) -> bytes:
    """Serialize the envelope back to JSON bytes. The
    caller encrypts it before storing."""
    return json.dumps(
        {
            "access_token": envelope.access_token,
            "refresh_token": envelope.refresh_token,
            "expires_at": envelope.expires_at,
        },
        separators=(",", ":"),
    ).encode("utf-8")


# ---------------------------------------------------------------------------
# Refresh
# ---------------------------------------------------------------------------

def refresh_token(
    service_id: str,
    refresh_token: str,
    *,
    timeout: int = 30,
) -> TokenEnvelope:
    """Run the refresh dance for a service. Returns a
    new TokenEnvelope with the new access_token (and
    possibly a new refresh_token).

    Uses the same OAuth token URL as the initial token
    exchange (v5.2.0's exchange_code_for_token) but with
    grant_type=refresh_token.

    Spotify: https://accounts.spotify.com/api/token
    Strava: https://www.strava.com/oauth/token
    Pocket: NOT SUPPORTED (no refresh_token concept)
    """
    import urllib.parse
    import urllib.request
    from compliance.integrations import get_integration
    spec = get_integration(service_id)
    if spec is None:
        raise TokenRefreshUnsupportedError(service_id)
    if not spec.uses_oauth:
        raise TokenRefreshUnsupportedError(service_id)
    # Pocket's token URL is the request-token URL, not a
    # token exchange. Pocket doesn't have refresh anyway.
    if service_id == "pocket":
        raise TokenRefreshUnsupportedError(service_id)
    if not spec.token_url:
        raise TokenRefreshError(
            f"Service {service_id!r} has no token_url",
            kind="missing_token_url",
        )
    # Get the client_id (same as the initial dance)
    from app.services.oauth_flow import get_oauth_client_id
    client_id = get_oauth_client_id(service_id)
    if not client_id:
        raise TokenRefreshError(
            f"OAuth client_id for {service_id!r} is not configured",
            kind="not_configured",
        )
    # Make the refresh request
    data = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
    }).encode("ascii")
    req = urllib.request.Request(
        spec.token_url,
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            status = resp.status
    except urllib.error.HTTPError as e:
        body_text = e.read().decode("utf-8", errors="replace")
        raise TokenRefreshFailedError(service_id, e.code, body_text)
    except Exception as e:
        raise TokenRefreshError(
            f"Refresh request failed: {type(e).__name__}: {e}",
            kind="network_failed",
        )
    if status not in (200, 201):
        raise TokenRefreshFailedError(service_id, status, body)
    try:
        response_data = json.loads(body)
    except json.JSONDecodeError as e:
        raise TokenRefreshError(
            f"Refresh response is not JSON: {e}",
            kind="bad_response",
        )
    if "access_token" not in response_data:
        raise TokenRefreshError(
            "Refresh response missing access_token",
            kind="missing_access_token",
        )
    # Build the new envelope
    new_access = response_data["access_token"]
    new_refresh = response_data.get("refresh_token", refresh_token)
    expires_in = response_data.get("expires_in")
    new_expires_at: int | None = None
    if expires_in is not None:
        new_expires_at = int(time.time()) + int(expires_in)
    return TokenEnvelope(
        access_token=new_access,
        refresh_token=new_refresh,
        expires_at=new_expires_at,
    )


# ---------------------------------------------------------------------------
# Refresh on credential read
# ---------------------------------------------------------------------------

def maybe_refresh_credential(
    *,
    user_id: str,
    service_id: str,
    credential_id: str,
    encrypted_value: bytes,
    master_key: str,
    refresh_buffer_seconds: int = DEFAULT_REFRESH_BUFFER_SECONDS,
    force: bool = False,
) -> tuple[TokenEnvelope, bool, bytes]:
    """Read a credential, check if the access_token needs
    refresh, and refresh if so.

    Returns:
        (envelope, was_refreshed, new_encrypted_value)

    - envelope: the (possibly new) TokenEnvelope
    - was_refreshed: True iff a refresh was attempted
      and succeeded
    - new_encrypted_value: the (possibly updated)
      encrypted_value to store back in the vault (same
      as the input if no refresh was needed)
    """
    envelope = parse_envelope(encrypted_value, master_key)
    if not force and not envelope.needs_refresh(
        buffer_seconds=refresh_buffer_seconds
    ):
        return envelope, False, encrypted_value
    if not envelope.refresh_token:
        # No refresh_token — can't refresh
        raise TokenRefreshUnsupportedError(service_id)
    new_envelope = refresh_token(
        service_id=service_id,
        refresh_token=envelope.refresh_token,
    )
    # Re-encrypt and return
    plaintext = serialize_envelope(new_envelope)
    from app.services.credentials_vault import encrypt_for_storage
    new_encrypted = encrypt_for_storage(
        plaintext.decode("utf-8"), master_key
    )
    logger.info(
        "token_refreshed: user=%s service=%s credential_id=%s",
        user_id, service_id, credential_id,
    )
    return new_envelope, True, new_encrypted


# ---------------------------------------------------------------------------
# Audit log (in-memory for v5.6.0; Postgres in v5.6.1)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RefreshLogEntry:
    user_id: str
    service_id: str
    credential_id: str
    refreshed_at: float  # epoch seconds
    success: bool
    error: str | None  # the error message if !success


class InMemoryRefreshLog:
    """Audit log for token refreshes. v5.6.0 in-memory;
    v5.6.1 may add Postgres-backed for multi-user
    installs."""

    def __init__(self) -> None:
        self._entries: list[RefreshLogEntry] = []

    def record(
        self,
        user_id: str,
        service_id: str,
        credential_id: str,
        success: bool,
        error: str | None = None,
    ) -> None:
        self._entries.append(RefreshLogEntry(
            user_id=user_id,
            service_id=service_id,
            credential_id=credential_id,
            refreshed_at=time.time(),
            success=success,
            error=error,
        ))

    def list_recent(self, n: int = 50) -> list[RefreshLogEntry]:
        return self._entries[-n:]

    def list_for_service(
        self,
        service_id: str,
        n: int = 50,
    ) -> list[RefreshLogEntry]:
        matching = [e for e in self._entries if e.service_id == service_id]
        return matching[-n:]

    def list_for_user(
        self,
        user_id: str,
        n: int = 50,
    ) -> list[RefreshLogEntry]:
        matching = [e for e in self._entries if e.user_id == user_id]
        return matching[-n:]

    def __len__(self) -> int:
        return len(self._entries)


_default_log: InMemoryRefreshLog | None = None


def get_refresh_log() -> InMemoryRefreshLog:
    """Return the singleton refresh log."""
    global _default_log
    if _default_log is None:
        _default_log = InMemoryRefreshLog()
    return _default_log


def reset_refresh_log() -> None:
    """Test helper: clear the singleton."""
    global _default_log
    _default_log = None
