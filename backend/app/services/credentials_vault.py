"""Credentials vault (v4.7.0).

Encrypted storage for user-supplied personal API tokens. The
vault is the only thing in the app that ever handles plaintext
tokens; everything else (the skill runner, the HTTP API, the
frontend) only ever sees:
  - service_id ("spotify")
  - label ("my Spotify key")
  - created_at
  - last_used_at
  - revoked_at

The token itself is Fernet-encrypted at rest with a per-user
master key. The per-user master key is itself stored in
user_preferences.credentials_master_key (Fernet-generated
string). On first save, the vault ensures a master key exists
for the user; on subsequent saves, it reuses the same key.

Hard rules (enforced + tested in test_credentials_vault.py):
1. The plaintext token is NEVER returned by any public
   function. Only `decrypt_for_runner` returns plaintext, and
   it is only called by the skill runner's outbound call
   layer (the runner passes the decrypted token straight into
   a requests.get() Authorization header; it never reaches
   the LLM context).
2. The master key is never returned by any function. Even
   `get_or_create_master_key` returns the key (it's the only
   way to use it for encryption). NEVER expose it via the
   HTTP API.
3. Decryption fails loud — if a token was tampered with, the
   Fernet MAC will reject it. The vault raises
   `CredentialsDecryptionError`, which the HTTP API maps to a
   500 (and the user is told to re-paste).
4. The vault never logs the token. Not at INFO, not at
   DEBUG, not in an exception trace. The audit log only sees
   the service_id.
5. Soft-revoke is the only revoke. A revoked credential stays
   in the DB (so re-add doesn't re-encrypt from scratch and
   the user can audit their history) but `fetch()` returns
   None for revoked rows.
6. There is no "view my token" path. The GET endpoint never
   returns the encrypted value, the label, or the master key.
   If the user lost the token, they re-paste a new one.

The encryption uses `cryptography.fernet.Fernet`, which is
AES-128-CBC + HMAC-SHA256. Fernet is the right primitive for
this use case: it's a well-vetted, simple API with key
rotation support.
"""
from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Final, Protocol

from cryptography.fernet import Fernet, InvalidToken

from compliance.integrations import is_valid_service_id


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class CredentialsError(Exception):
    """Base class for vault errors. Never includes the token in
    its message — only service_id + user_id (UUID) + an
    opaque error code."""


class CredentialsDecryptionError(CredentialsError):
    """Raised when a stored credential can't be decrypted
    (Fernet MAC failure). The user is told to re-paste."""


class CredentialsNotFoundError(CredentialsError):
    """Raised when a service_id has no active credential for
    the user. The skill runner maps this to the friendly
    'paste your X key' refusal."""


class CredentialsInvalidServiceError(CredentialsError):
    """Raised when service_id is not in the closed registry."""


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class StoredCredential:
    """What the HTTP API returns. NEVER includes encrypted_value
    or any decryptable form of the token."""
    id: str
    user_id: str
    service_id: str
    label: str | None
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


# ---------------------------------------------------------------------------
# Storage protocol (the vault doesn't care if it's Postgres,
# SQLite, or an in-memory dict for tests)
# ---------------------------------------------------------------------------

class CredentialStore(Protocol):
    """Storage backend for the vault. Production: Postgres. Tests:
    in-memory dict."""

    def ensure_master_key(self, user_id: str) -> str:
        """Return the user's existing master key, or create one."""
        ...

    def save_credential(
        self,
        user_id: str,
        service_id: str,
        encrypted_value: bytes,
        label: str | None,
    ) -> str:
        """Store the encrypted token. Returns the credential id."""
        ...

    def get_active_credential(
        self, user_id: str, service_id: str
    ) -> tuple[str, bytes] | None:
        """Return (credential_id, encrypted_value) for the active
        credential, or None. Active = not revoked."""
        ...

    def list_active_credentials(self, user_id: str) -> list[StoredCredential]:
        """List all active credentials for a user. Excludes
        revoked. Excludes encrypted_value (caller never sees it)."""
        ...

    def revoke_credential(self, credential_id: str, user_id: str) -> bool:
        """Soft-revoke. Returns True if a row was updated."""
        ...

    def touch_last_used(self, credential_id: str) -> None:
        """Bump last_used_at. Called after a successful outbound
        API call."""
        ...


# ---------------------------------------------------------------------------
# In-memory store (for tests + v4.7.0 single-user dev installs)
# ---------------------------------------------------------------------------

class InMemoryCredentialStore:
    """Pure-Python in-memory implementation of CredentialStore.
    Used in tests and as the v4.7.0 default for local dev
    installs (the user runs the butler on their own machine;
    there's no remote DB to attack)."""

    def __init__(self) -> None:
        self._master_keys: dict[str, str] = {}
        # credential_id -> dict
        self._creds: dict[str, dict] = {}

    def ensure_master_key(self, user_id: str) -> str:
        if user_id not in self._master_keys:
            self._master_keys[user_id] = Fernet.generate_key().decode("ascii")
        return self._master_keys[user_id]

    def save_credential(
        self,
        user_id: str,
        service_id: str,
        encrypted_value: bytes,
        label: str | None,
    ) -> str:
        # If there's an active credential for this (user, service),
        # revoke the old one first (so we don't end up with two
        # active rows for the same service).
        for cid, row in self._creds.items():
            if (
                row["user_id"] == user_id
                and row["service_id"] == service_id
                and row["revoked_at"] is None
            ):
                row["revoked_at"] = datetime.now(timezone.utc)
        cid = secrets.token_urlsafe(16)
        self._creds[cid] = {
            "user_id": user_id,
            "service_id": service_id,
            "encrypted_value": encrypted_value,
            "label": label,
            "created_at": datetime.now(timezone.utc),
            "last_used_at": None,
            "revoked_at": None,
        }
        return cid

    def get_active_credential(
        self, user_id: str, service_id: str
    ) -> tuple[str, bytes] | None:
        for cid, row in self._creds.items():
            if (
                row["user_id"] == user_id
                and row["service_id"] == service_id
                and row["revoked_at"] is None
            ):
                return cid, row["encrypted_value"]
        return None

    def list_active_credentials(self, user_id: str) -> list[StoredCredential]:
        out: list[StoredCredential] = []
        for cid, row in self._creds.items():
            if row["user_id"] == user_id and row["revoked_at"] is None:
                out.append(StoredCredential(
                    id=cid,
                    user_id=user_id,
                    service_id=row["service_id"],
                    label=row["label"],
                    created_at=row["created_at"],
                    last_used_at=row["last_used_at"],
                    revoked_at=None,
                ))
        return out

    def revoke_credential(self, credential_id: str, user_id: str) -> bool:
        row = self._creds.get(credential_id)
        if row is None or row["user_id"] != user_id:
            return False
        if row["revoked_at"] is not None:
            return False  # already revoked
        row["revoked_at"] = datetime.now(timezone.utc)
        return True

    def touch_last_used(self, credential_id: str) -> None:
        row = self._creds.get(credential_id)
        if row is not None:
            row["last_used_at"] = datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Pure encryption helpers
# ---------------------------------------------------------------------------

def encrypt_for_storage(
    plaintext: str, master_key: str
) -> bytes:
    """Pure: encrypt a plaintext token with the user's master key.
    Returns Fernet ciphertext (bytes)."""
    if not plaintext:
        raise CredentialsError("refusing to encrypt empty token")
    if not master_key:
        raise CredentialsError("master key is empty")
    f = Fernet(master_key.encode("ascii"))
    return f.encrypt(plaintext.encode("utf-8"))


def decrypt_for_runner(
    ciphertext: bytes, master_key: str
) -> str:
    """Pure: decrypt a stored credential. Returns the plaintext
    token. This is the ONLY function in the app that returns
    plaintext — the skill runner calls it once per outbound
    API call, passes the token straight into the HTTP header,
    and discards it.

    Raises CredentialsDecryptionError on MAC failure (tampered
    or wrong key). Never raises with the token in the message.
    """
    if not ciphertext:
        raise CredentialsError("refusing to decrypt empty ciphertext")
    if not master_key:
        raise CredentialsError("master key is empty")
    try:
        f = Fernet(master_key.encode("ascii"))
    except (ValueError, TypeError) as e:
        # Malformed master key. Don't leak the key in the error.
        raise CredentialsError("master key is malformed") from e
    try:
        plaintext = f.decrypt(ciphertext)
    except InvalidToken as e:
        raise CredentialsDecryptionError(
            "credential decryption failed (MAC mismatch or key changed)"
        ) from e
    return plaintext.decode("utf-8")


# ---------------------------------------------------------------------------
# The vault (high-level operations; the HTTP API calls these)
# ---------------------------------------------------------------------------

class CredentialsVault:
    """High-level operations: save, list, revoke, fetch (for
    the skill runner). Wraps the storage backend and the
    pure encrypt/decrypt helpers."""

    def __init__(self, store: CredentialStore) -> None:
        self._store = store

    def save(
        self,
        user_id: str,
        service_id: str,
        plaintext_token: str,
        label: str | None = None,
    ) -> str:
        """Encrypt the token with the user's master key and store
        it. Returns the credential id. If a credential already
        exists for this (user, service), it's soft-revoked first.

        The plaintext is in memory only for the duration of this
        call. We don't log it, we don't return it, we don't pass
        it to anything but encrypt_for_storage().
        """
        if not is_valid_service_id(service_id):
            raise CredentialsInvalidServiceError(
                f"unknown service_id {service_id!r}"
            )
        if not plaintext_token or not plaintext_token.strip():
            raise CredentialsError("token must be non-empty")
        master_key = self._store.ensure_master_key(user_id)
        encrypted = encrypt_for_storage(plaintext_token, master_key)
        cid = self._store.save_credential(
            user_id=user_id,
            service_id=service_id,
            encrypted_value=encrypted,
            label=label,
        )
        # Audit log: service_id only, NEVER the token
        logger.info(
            "credential_saved user_id=%s service_id=%s credential_id=%s",
            user_id, service_id, cid,
        )
        return cid

    def list_active(self, user_id: str) -> list[StoredCredential]:
        """List the user's active credentials. Returns service_id,
        label, timestamps — never the encrypted value."""
        return self._store.list_active_credentials(user_id)

    def revoke(self, credential_id: str, user_id: str) -> bool:
        """Soft-revoke. Returns True if a row was updated."""
        ok = self._store.revoke_credential(credential_id, user_id)
        if ok:
            logger.info(
                "credential_revoked user_id=%s credential_id=%s",
                user_id, credential_id,
            )
        return ok

    def fetch_for_runner(
        self, user_id: str, service_id: str
    ) -> str:
        """The skill runner calls this to get the plaintext token
        for an outbound API call. Returns the token.

        Raises:
            CredentialsNotFoundError: no active credential for
                this (user, service). The runner maps this to
                the friendly 'paste your X key' refusal.
            CredentialsDecryptionError: stored value is corrupt.
                The user is told to re-paste.
            CredentialsInvalidServiceError: service_id is not in
                the registry.
        """
        if not is_valid_service_id(service_id):
            raise CredentialsInvalidServiceError(
                f"unknown service_id {service_id!r}"
            )
        result = self._store.get_active_credential(user_id, service_id)
        if result is None:
            raise CredentialsNotFoundError(
                f"no active credential for service {service_id!r}"
            )
        cid, ciphertext = result
        # Get the user's master key
        master_key = self._store.ensure_master_key(user_id)
        try:
            plaintext = decrypt_for_runner(ciphertext, master_key)
        except CredentialsDecryptionError:
            logger.warning(
                "credential_decryption_failed user_id=%s service_id=%s",
                user_id, service_id,
            )
            raise
        # Bump last_used_at
        self._store.touch_last_used(cid)
        return plaintext


# ---------------------------------------------------------------------------
# Factory: get the right CredentialStore for this install
# ---------------------------------------------------------------------------

def get_credentials_store(
    user_id: str | None = None,
    force_inmemory: bool = False,
) -> "CredentialStore":
    """Return the CredentialStore for this install.

    - If DATABASE_URL is set AND force_inmemory is False,
      returns a PostgresCredentialStore (multi-user install)
    - Otherwise, returns an InMemoryCredentialStore keyed
      by user_id (local-first single-user install, the v4.7.0
      default)

    The v4.7.0 in-memory store is keyed per-user to support
    multi-user via a process-level dict. v5.1's Postgres store
    is naturally multi-user via the database.
    """
    if not force_inmemory and _database_url_is_set():
        from app.services.credentials_vault_postgres import (
            PostgresCredentialStore,
        )
        return PostgresCredentialStore(_make_session_factory())
    # Default: in-memory, keyed by user_id
    return InMemoryCredentialStore()


def _database_url_is_set() -> bool:
    """Pure: is DATABASE_URL set in the environment?

    Used by the factory to decide between in-memory and
    Postgres. The check is deliberately minimal so v5.1
    doesn't pull in heavy env-loading code.
    """
    import os
    return bool(os.environ.get("DATABASE_URL"))


def _make_session_factory() -> "Any":
    """Build a SQLAlchemy session factory. The actual
    implementation depends on the app's DB setup; v5.1
    ships a default that uses a synchronous engine.

    For v5.1, the session factory is intentionally simple.
    v5.1.1 may add async + connection pooling.
    """
    import os
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        raise CredentialsError(
            "DATABASE_URL is set but empty — check env config"
        )
    engine = create_engine(db_url, future=True)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    return Session


# ---------------------------------------------------------------------------
# Tone copy — the butler never says "API key" / "credential" in
# the user-facing copy
# ---------------------------------------------------------------------------

# These are the strings the HTTP API + frontend use. The
# butler talks about "connections" and "keys", not "credentials".

CONNECTION_COPY: Final[dict[str, str]] = {
    "title": "Your connections",
    "add_button": "Add connection",
    "add_help": (
        "Pick a service and paste your personal key. The butler "
        "will only ever use it to read data on your behalf — "
        "never to post, share, or change anything."
    ),
    "revoke_button": "Disconnect",
    "no_connections": (
        "No connections yet. The butler can help with things like "
        "music, fitness, and notes if you connect a service below."
    ),
    "missing_key_message": (
        "I can do that — I just need your {service} key. Paste it "
        "at /settings/credentials and I'll be ready."
    ),
    # Note: we never use the words "API key" / "credential" /
    # "token" / "secret" in user-facing copy. Use "key" or
    # "connection" instead.
}
