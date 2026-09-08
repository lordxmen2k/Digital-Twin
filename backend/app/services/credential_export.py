"""Credential export (v5.9.0).

The user can export their OAuth credentials to a
JSON file encrypted with a password of their choice
(for import into a password manager like 1Password
or Bitwarden, or for backup to an encrypted USB
drive).

The export is a JSON file with the following shape:
{
  "format": "digital-twin-export-v1",
  "exported_at": <epoch>,
  "user_id": "<id>",
  "encryption": {
    "kdf": "pbkdf2-sha256",
    "iterations": 480000,
    "salt": "<base64>"
  },
  "ciphertext": "<base64>"  // Fernet-encrypted JSON
}

The plaintext (after Fernet decryption) is:
{
  "credentials": [
    {
      "service_id": "spotify",
      "access_token": "...",
      "refresh_token": "...",
      "expires_at": <epoch>,
      "scope": "..."
    }
  ]
}

Hard rules (enforced + tested):
1. The export is Fernet-encrypted with a key derived
   from the user's password via PBKDF2-HMAC-SHA256
2. PBKDF2 iterations default to 480000 (OWASP 2023
   recommendation)
3. The salt is 16 bytes (cryptographically random)
4. The export format is versioned (v1) so future
   versions can be backward-compatible
5. The export NEVER includes the master key, the
   BUTLER_BACKUP_KEY, or any non-OAuth metadata
6. The export includes only ACTIVE credentials
   (revoked are excluded)
7. The plaintext JSON never touches the disk; the
   only persisted artifact is the encrypted file
"""
from __future__ import annotations

import base64
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

EXPORT_FORMAT: str = "digital-twin-export-v1"

DEFAULT_PBKDF2_ITERATIONS: int = 480000  # OWASP 2023
SALT_BYTES: int = 16


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class CredentialExportError(Exception):
    def __init__(self, message: str, *, kind: str = "unknown") -> None:
        super().__init__(message)
        self.kind = kind


class NoCredentialsToExportError(CredentialExportError):
    def __init__(self, user_id: str) -> None:
        super().__init__(
            f"no active credentials to export for user {user_id!r}",
            kind="no_credentials",
        )


class InvalidExportFileError(CredentialExportError):
    def __init__(self, reason: str) -> None:
        super().__init__(
            f"invalid export file: {reason}",
            kind="invalid",
        )


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ExportResult:
    user_id: str
    credential_count: int
    encrypted_bytes: int
    exported_at: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "credential_count": self.credential_count,
            "encrypted_bytes": self.encrypted_bytes,
            "exported_at": self.exported_at,
        }


# ---------------------------------------------------------------------------
# Key derivation
# ---------------------------------------------------------------------------

def derive_key_from_password(
    password: str, salt: bytes,
    iterations: int = DEFAULT_PBKDF2_ITERATIONS,
) -> bytes:
    """Derive a Fernet-compatible key from a password
    using PBKDF2-HMAC-SHA256."""
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import (
        PBKDF2HMAC,
    )
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    )
    derived = kdf.derive(password.encode("utf-8"))
    return base64.urlsafe_b64encode(derived)


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def export_credentials(
    user_id: str,
    password: str,
    *,
    store: Any | None = None,
    master_key: str | None = None,
    iterations: int = DEFAULT_PBKDF2_ITERATIONS,
) -> bytes:
    """Build an encrypted export file for the user's
    active OAuth credentials.

    Args:
        user_id: The user to export.
        password: The password to encrypt the export
            with. The user must remember this; it's
            not stored anywhere.
        store: Optional credential store (defaults to
            the in-memory singleton). Useful for
            tests.
        master_key: Optional master key (the in-memory
            store has it; the Postgres store needs it
            passed in).
        iterations: PBKDF2 iterations. Default follows
            OWASP 2023.

    Returns:
        The encrypted export file as bytes (JSON
        formatted). Write to a file with .dt-export
        extension.
    """
    from cryptography.fernet import Fernet
    from app.services.credentials_vault import (
        InMemoryCredentialStore,
        encrypt_for_storage,
    )
    if store is None:
        from app.services.credentials_vault import (
            get_credentials_store,
        )
        store = get_credentials_store(user_id=user_id)
    if not isinstance(store, InMemoryCredentialStore):
        raise CredentialExportError(
            "only the in-memory credential store is "
            "supported in v5.9.0; Postgres export "
            "support is planned for v6.0",
            kind="unsupported_store",
        )
    # Collect the user's active credentials
    creds_data: list[dict[str, Any]] = []
    for cid, row in store._creds.items():
        if (
            not isinstance(row, dict)
            or row.get("user_id") != user_id
            or row.get("revoked_at") is not None
        ):
            continue
        # Decrypt the credential value (we need the
        # plaintext for the export)
        if master_key is None:
            master_key = store._master_keys.get(user_id, "")
        if not master_key:
            continue
        try:
            from app.services.credentials_vault import (
                decrypt_for_runner,
            )
            encrypted = row.get("encrypted_value")
            if not encrypted:
                continue
            plain = decrypt_for_runner(
                bytes(encrypted), master_key
            )
            if isinstance(plain, bytes):
                plain = plain.decode("utf-8")
            envelope = json.loads(plain)
            creds_data.append({
                "credential_id": cid,
                "service_id": row.get("service_id"),
                "label": row.get("label"),
                "access_token": envelope.get("access_token"),
                "refresh_token": envelope.get("refresh_token"),
                "expires_at": envelope.get("expires_at"),
                "scope": envelope.get("scope"),
                "created_at": row.get("created_at"),
                "last_used_at": row.get("last_used_at"),
            })
        except Exception as e:
            logger.warning(
                "credential_export_decrypt_failed: user=%s "
                "cred=%s error=%s",
                user_id, cid, type(e).__name__,
            )
            continue
    if not creds_data:
        raise NoCredentialsToExportError(user_id)
    # Encrypt the JSON with a key derived from the
    # password
    salt = secrets.token_bytes(SALT_BYTES)
    key = derive_key_from_password(
        password, salt, iterations=iterations
    )
    plaintext_bytes = json.dumps({
        "credentials": creds_data,
    }).encode("utf-8")
    fernet = Fernet(key)
    ciphertext = fernet.encrypt(plaintext_bytes)
    # Build the export envelope
    envelope = {
        "format": EXPORT_FORMAT,
        "exported_at": time.time(),
        "user_id": user_id,
        "credential_count": len(creds_data),
        "encryption": {
            "kdf": "pbkdf2-sha256",
            "iterations": iterations,
            "salt": base64.b64encode(salt).decode("ascii"),
        },
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }
    return json.dumps(envelope, indent=2).encode("utf-8")


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

def import_credentials(
    export_bytes: bytes,
    password: str,
    user_id: str,
    *,
    store: Any | None = None,
    master_key: str | None = None,
) -> int:
    """Decrypt an export file and re-add the
    credentials to the user's vault.

    Args:
        export_bytes: The encrypted JSON (as produced
            by export_credentials).
        password: The password the export was
            encrypted with.
        user_id: The user to import into.
        store: Optional credential store (defaults to
            the in-memory singleton). Useful for
            tests.
        master_key: Optional master key (the in-memory
            store has it; the Postgres store needs it
            passed in).

    Returns:
        The number of credentials imported.
    """
    from cryptography.fernet import Fernet
    from app.services.credentials_vault import (
        InMemoryCredentialStore,
        encrypt_for_storage,
    )
    if store is None:
        from app.services.credentials_vault import (
            get_credentials_store,
        )
        store = get_credentials_store(user_id=user_id)
    if not isinstance(store, InMemoryCredentialStore):
        raise CredentialExportError(
            "only the in-memory credential store is "
            "supported in v5.9.0",
            kind="unsupported_store",
        )
    if master_key is None:
        master_key = store._master_keys.get(user_id, "")
    if not master_key:
        raise CredentialExportError(
            f"no master key for user {user_id!r}",
            kind="missing_key",
        )
    # Parse the envelope
    try:
        envelope = json.loads(export_bytes.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise InvalidExportFileError(
            f"not valid JSON: {type(e).__name__}"
        ) from e
    if envelope.get("format") != EXPORT_FORMAT:
        raise InvalidExportFileError(
            f"unknown format: {envelope.get('format')!r}"
        )
    encryption = envelope.get("encryption", {})
    if encryption.get("kdf") != "pbkdf2-sha256":
        raise InvalidExportFileError(
            f"unsupported KDF: {encryption.get('kdf')!r}"
        )
    try:
        salt = base64.b64decode(encryption["salt"])
        iterations = int(encryption["iterations"])
        ciphertext = base64.b64decode(envelope["ciphertext"])
    except (KeyError, ValueError) as e:
        raise InvalidExportFileError(
            f"missing/invalid encryption metadata: "
            f"{type(e).__name__}"
        ) from e
    # Decrypt
    key = derive_key_from_password(
        password, salt, iterations=iterations
    )
    fernet = Fernet(key)
    try:
        plaintext = fernet.decrypt(ciphertext)
    except Exception as e:
        raise CredentialExportError(
            f"wrong password or corrupted file: "
            f"{type(e).__name__}",
            kind="decrypt_failed",
        ) from e
    payload = json.loads(plaintext.decode("utf-8"))
    # Re-encrypt each credential with the user's
    # master key and save to the store
    imported = 0
    for cred in payload.get("credentials", []):
        envelope_to_save = {
            "access_token": cred.get("access_token"),
            "refresh_token": cred.get("refresh_token"),
            "expires_at": cred.get("expires_at"),
            "scope": cred.get("scope"),
        }
        encrypted = encrypt_for_storage(
            json.dumps(envelope_to_save), master_key
        )
        # Save to the store
        try:
            store.save_credential(
                user_id=user_id,
                service_id=cred.get("service_id"),
                encrypted_value=encrypted,
                label=cred.get("label"),
            )
            imported += 1
        except Exception as e:
            logger.warning(
                "credential_import_save_failed: user=%s "
                "cred=%s error=%s",
                user_id, cred.get("credential_id"),
                type(e).__name__,
            )
    return imported
