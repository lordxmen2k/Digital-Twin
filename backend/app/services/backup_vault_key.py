"""Backup encryption using the credentials vault master key (v5.5.0).

The v5.3.0 / v5.3.1 backup module requires a separate
BUTLER_BACKUP_KEY environment variable. v5.5.0 adds a
fallback: when BUTLER_BACKUP_KEY is not set, the butler
uses the credentials vault master key (the same Fernet
key that encrypts the user's OAuth tokens).

This means:
- Single-user install: the user already configured
  BUTLER_MASTER_KEY (or the credentials vault is using
  the per-user master key from user_preferences).
  Backups now "just work" with the same key.
- Multi-user install: each user's backups are encrypted
  with their own vault master key. When restoring,
  the user_id is required to pick the right key.

Hard rules (enforced + tested):
1. BUTLER_BACKUP_KEY takes precedence (legacy behavior)
2. If BUTLER_BACKUP_KEY is not set, fall back to the
   user-level credentials vault master key
3. The fallback key is fetched from the per-user
   credentials vault (which auto-generates one if it
   doesn't exist)
4. The key is NEVER logged, NEVER returned to the LLM,
   NEVER sent to the frontend
5. The envelope format includes a `key_source` field
   so a restore knows which key to use:
   - "env": BUTLER_BACKUP_KEY
   - "user_vault": per-user credentials vault key
6. Multi-user restore requires the user_id (which is
   already in the envelope)
"""
from __future__ import annotations

import logging
import os
from typing import Any


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Key sources
# ---------------------------------------------------------------------------

KEY_SOURCE_ENV = "env"
KEY_SOURCE_USER_VAULT = "user_vault"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class BackupVaultKeyError(Exception):
    """Base error for backup-vault-key operations."""
    def __init__(self, message: str, *, kind: str = "unknown") -> None:
        super().__init__(message)
        self.kind = kind


class BackupVaultKeyNotFoundError(BackupVaultKeyError):
    """No key available — neither BUTLER_BACKUP_KEY nor a
    user-vault key."""
    def __init__(self, user_id: str | None = None) -> None:
        msg = (
            "No backup encryption key available. Set "
            "BUTLER_BACKUP_KEY in backend/.env, or configure "
            "the credentials vault master key (it auto-generates "
            "on first use)."
        )
        if user_id is not None:
            msg += f" (user_id={user_id!r})"
        super().__init__(msg, kind="not_found")
        self.user_id = user_id


# ---------------------------------------------------------------------------
# Key resolution
# ---------------------------------------------------------------------------

def get_backup_encryption_key(
    user_id: str = "default",
) -> tuple[str, str]:
    """Return (key, key_source) for encrypting a backup.

    Resolution order:
    1. BUTLER_BACKUP_KEY env var (if set) → ("env")
    2. credentials vault master key for user_id → ("user_vault")

    Raises BackupVaultKeyNotFoundError if neither is available.
    """
    # 1. env var takes precedence
    env_key = os.environ.get("BUTLER_BACKUP_KEY", "")
    if env_key:
        return env_key, KEY_SOURCE_ENV
    # 2. credentials vault master key
    try:
        from app.services.credentials_vault import get_credentials_store
        store = get_credentials_store(user_id=user_id)
        vault_key = store.ensure_master_key(user_id)
        if vault_key:
            return vault_key, KEY_SOURCE_USER_VAULT
    except Exception as e:
        logger.warning(
            "backup_vault_key_fetch_failed: user=%s error=%s",
            user_id, type(e).__name__,
        )
    # Neither is available
    raise BackupVaultKeyNotFoundError(user_id)


def has_backup_key(user_id: str = "default") -> bool:
    """Pure: is a backup encryption key available (env var
    or user vault)? Returns True if so, False if neither
    is set. Does NOT raise."""
    try:
        get_backup_encryption_key(user_id)
        return True
    except BackupVaultKeyNotFoundError:
        return False


# ---------------------------------------------------------------------------
# Key source detection (for restore compatibility)
# ---------------------------------------------------------------------------

def key_source_from_envelope(envelope: dict[str, Any]) -> str:
    """Pure: extract the key_source from a backup envelope.

    v5.5.0 envelopes have a top-level "key_source" field.
    v5.3.x / v5.4.0 envelopes don't (they were always
    BUTLER_BACKUP_KEY). For those, we default to "env".
    """
    return envelope.get("key_source", KEY_SOURCE_ENV)
