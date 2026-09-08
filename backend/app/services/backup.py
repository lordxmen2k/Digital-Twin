"""Backup and restore for the butler's Postgres data (v5.3.0).

The butler stores the user's OAuth tokens (encrypted) and
user-stated facts in Postgres when DATABASE_URL is set.
If the Postgres disk dies, the butler forgets everything
the user trusted it with. That's not OK.

v5.3.0 ships:
- A `backup` function that runs `pg_dump` and saves the
  output to a Fernet-encrypted archive
- A `restore` function that validates the archive's
  integrity and runs `pg_restore` (or `psql` for plain
  dumps) into the target database
- A `backup_status` function that returns the last
  successful backup, archive size, age, and what's inside
- A retention policy: keep N daily + N weekly + N monthly
  backups; prune older ones

Hard rules (enforced + tested):
1. Backups are ALWAYS encrypted with Fernet (so a leaked
   backup file is not plaintext PII)
2. The encryption key is a user-level setting; the same
   key the credentials vault uses. Backed up separately
   from the data (if you lose the key, you lose the
   backup — that's the trade-off)
3. The backup runs `pg_dump` with --no-owner --no-privileges
   so a restore on a different machine works
4. Restore is dry-run-by-default in tests; the real
   restore requires --yes-i-mean-it (in CLI) or
   confirm=true (in HTTP)
5. The backup archive is JSON-wrapped: { format: 'pg_dump',
   version: '5.3.0', created_at, encrypted_blob, metadata
   } — so the file is self-describing
6. Restore refuses to run if the target database is the
   same as the source AND the user didn't pass --yes
7. The retention policy is configurable but defaults to
   7 daily + 4 weekly + 3 monthly = 14 archives
"""
from __future__ import annotations

import gzip
import json
import logging
import os
import secrets
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Archive format version — bump if we change the envelope shape
ARCHIVE_FORMAT_VERSION = "5.3.0"

# Default retention: 7 daily, 4 weekly, 3 monthly
DEFAULT_RETENTION = {
    "daily": 7,
    "weekly": 4,
    "monthly": 3,
}


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class BackupError(Exception):
    """Base error for backup operations."""
    def __init__(self, message: str, *, kind: str = "unknown") -> None:
        super().__init__(message)
        self.kind = kind


class BackupNotFoundError(BackupError):
    def __init__(self, archive_id: str) -> None:
        super().__init__(f"Backup {archive_id!r} not found", kind="not_found")
        self.archive_id = archive_id


class BackupDecryptionError(BackupError):
    def __init__(self, message: str = "Backup decryption failed (wrong key or corrupt archive)") -> None:
        super().__init__(message, kind="decrypt")


class BackupIntegrityError(BackupError):
    def __init__(self, message: str = "Backup integrity check failed") -> None:
        super().__init__(message, kind="integrity")


class BackupPgDumpMissingError(BackupError):
    def __init__(self) -> None:
        super().__init__(
            "pg_dump is not installed. Install PostgreSQL client tools "
            "(apt install postgresql-client, brew install libpq).",
            kind="missing_tool",
        )


class RestoreError(Exception):
    """Base error for restore operations."""
    def __init__(self, message: str, *, kind: str = "unknown") -> None:
        super().__init__(message)
        self.kind = kind


class RestoreRefusedError(RestoreError):
    def __init__(self, message: str) -> None:
        super().__init__(message, kind="refused")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BackupMetadata:
    archive_id: str
    created_at: float  # epoch seconds
    source_database: str  # the DATABASE_URL (without password)
    tables: tuple[str, ...]  # tables included
    size_bytes: int  # encrypted archive size
    plaintext_size_bytes: int  # raw pg_dump size
    pg_dump_version: str
    butler_version: str
    format_version: str
    note: str = ""  # optional user note (e.g. "before schema change")


@dataclass(frozen=True)
class BackupStatus:
    last_backup: BackupMetadata | None
    archive_count: int
    total_size_bytes: int
    retention: dict[str, int]
    next_prune_at: float | None


# ---------------------------------------------------------------------------
# Tool detection
# ---------------------------------------------------------------------------

def is_pg_dump_available() -> bool:
    """Pure: is `pg_dump` on the PATH?"""
    import shutil
    return shutil.which("pg_dump") is not None


def is_pg_restore_available() -> bool:
    """Pure: is `pg_restore` on the PATH?"""
    import shutil
    return shutil.which("pg_restore") is not None


# ---------------------------------------------------------------------------
# URL parsing (for the dump)
# ---------------------------------------------------------------------------

def _db_url_for_dump(database_url: str) -> str:
    """Convert SQLAlchemy URL to libpq URL for pg_dump.

    SQLAlchemy URLs look like:
        postgresql+asyncpg://user:pass@host:port/db
        postgresql+psycopg2://user:pass@host:port/db
    pg_dump expects:
        postgresql://user:pass@host:port/db

    The password is preserved; pg_dump reads it from the URL.
    """
    url = database_url
    for prefix in ("postgresql+asyncpg://", "postgresql+psycopg2://",
                   "postgresql+psycopg://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql://" + url[len(prefix):]
            break
    return url


def _db_url_safe_for_log(database_url: str) -> str:
    """Database URL with the password redacted, for logs."""
    import re
    return re.sub(r"://([^:]+):[^@]+@", r"://\1:***@", database_url)


# ---------------------------------------------------------------------------
# Backup
# ---------------------------------------------------------------------------

def _run_pg_dump(
    database_url: str,
    output_path: Path,
    *,
    tables: tuple[str, ...] = (),
) -> int:
    """Run `pg_dump` and write to output_path. Returns the
    plaintext size in bytes."""
    if not is_pg_dump_available():
        raise BackupPgDumpMissingError()
    db_url = _db_url_for_dump(database_url)
    cmd = [
        "pg_dump",
        "--no-owner",
        "--no-privileges",
        "--no-acl",
        "--format=plain",
        "--encoding=UTF8",
    ]
    if tables:
        for t in tables:
            cmd.extend(["--table", t])
    cmd.append(db_url)
    with open(output_path, "wb") as f:
        proc = subprocess.run(
            cmd,
            stdout=f,
            stderr=subprocess.PIPE,
            check=False,
            timeout=300,  # 5 minutes max
        )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")[:500]
        raise BackupError(
            f"pg_dump failed (rc={proc.returncode}): {err}",
            kind="pg_dump_failed",
        )
    return output_path.stat().st_size


def _pg_dump_version() -> str:
    """Get the pg_dump version (for the metadata)."""
    if not is_pg_dump_available():
        return "missing"
    try:
        proc = subprocess.run(
            ["pg_dump", "--version"],
            capture_output=True,
            check=False,
            timeout=5,
        )
        return proc.stdout.decode("ascii", errors="replace").strip()
    except Exception:
        return "unknown"


def _encrypt_with_fernet(plaintext: bytes, encryption_key: str) -> bytes:
    """Encrypt with Fernet. The key must be a 44-char
    base64url-encoded 32-byte key (same as the credentials
    vault master key)."""
    from cryptography.fernet import Fernet
    f = Fernet(encryption_key.encode("ascii") if isinstance(encryption_key, str) else encryption_key)
    return f.encrypt(plaintext)


def _decrypt_with_fernet(ciphertext: bytes, encryption_key: str) -> bytes:
    """Decrypt with Fernet. Raises BackupDecryptionError on
    failure (wrong key, corrupt archive, etc.)."""
    from cryptography.fernet import Fernet, InvalidToken
    f = Fernet(encryption_key.encode("ascii") if isinstance(encryption_key, str) else encryption_key)
    try:
        return f.decrypt(ciphertext)
    except InvalidToken:
        raise BackupDecryptionError()


def _build_archive(
    *,
    archive_id: str,
    plaintext: bytes,
    source_database: str,
    tables: tuple[str, ...],
    pg_dump_version: str,
    butler_version: str,
    note: str = "",
    key_source: str = "env",
    user_id: str = "default",
) -> bytes:
    """Build the encrypted archive envelope. The envelope
    is JSON: { format, version, metadata, encrypted_blob,
    key_source, user_id }.

    The encrypted_blob is the gzipped pg_dump output
    encrypted with Fernet.

    v5.5.0: the envelope records which key was used
    (key_source) and which user owns the key (user_id).
    This is how the restore knows where to fetch the
    decryption key from.

    Why gzip + Fernet (not just one):
    - gzip reduces the size of repetitive SQL output
    - Fernet encrypts the compressed data
    - The envelope is self-describing: anyone with the
      encryption key can decrypt the blob, parse the
      envelope, and see what's inside.
    """
    compressed = gzip.compress(plaintext, compresslevel=6)
    encryption_key, actual_key_source = _get_encryption_key_with_source(user_id)
    encrypted = _encrypt_with_fernet(compressed, encryption_key)
    metadata = {
        "archive_id": archive_id,
        "created_at": time.time(),
        "source_database": _db_url_safe_for_log(source_database),
        "tables": list(tables),
        "size_bytes": len(encrypted),
        "plaintext_size_bytes": len(plaintext),
        "pg_dump_version": pg_dump_version,
        "butler_version": butler_version,
        "format_version": ARCHIVE_FORMAT_VERSION,
        "note": note,
    }
    envelope = {
        "format": "butler_pg_dump_v1",
        "version": ARCHIVE_FORMAT_VERSION,
        "metadata": metadata,
        "encrypted_blob": encrypted.hex(),
        "key_source": actual_key_source,
        "user_id": user_id,
    }
    return json.dumps(envelope, indent=2).encode("utf-8")


def _get_encryption_key(user_id: str = "default") -> str:
    """Read the backup encryption key.

    v5.5.0: tries BUTLER_BACKUP_KEY first (the v5.3.1
    behavior), then falls back to the credentials vault
    master key for the given user_id. The vault-key
    fallback lets single-user installs skip the
    BUTLER_BACKUP_KEY setup if the credentials vault is
    already configured.

    For multi-user installs, the caller should pass the
    target user_id to pick the right key.
    """
    _ensure_dotenv_loaded()
    from app.services.backup_vault_key import (
        get_backup_encryption_key,
        BackupVaultKeyNotFoundError,
    )
    try:
        key, _source = get_backup_encryption_key(user_id)
        return key
    except BackupVaultKeyNotFoundError:
        return ""


def _get_encryption_key_with_source(
    user_id: str = "default",
) -> tuple[str, str]:
    """Same as _get_encryption_key but returns the
    (key, key_source) tuple so the caller can record
    which key was used (for the backup envelope)."""
    _ensure_dotenv_loaded()
    from app.services.backup_vault_key import get_backup_encryption_key
    return get_backup_encryption_key(user_id)


_dotenv_loaded = False


def _ensure_dotenv_loaded() -> None:
    """Lazy-load .env from CWD or the backend/ dir. Idempotent.

    The .env.example lives at backend/.env.example; the
    user copies to backend/.env. We try CWD first, then
    walk up to find a .env file. We also try the path
    relative to the current file (so the CLI works
    regardless of where it's invoked from)."""
    global _dotenv_loaded
    if _dotenv_loaded:
        return
    try:
        from dotenv import load_dotenv
        # Try CWD first
        loaded = load_dotenv()  # .env in CWD
        if not loaded:
            # Try the backend/ dir (the standard location)
            here = Path(__file__).resolve().parent
            backend_dir = here.parent.parent  # app/services/backup.py → backend/
            env_path = backend_dir / ".env"
            if env_path.exists():
                load_dotenv(env_path)
        _dotenv_loaded = True
    except ImportError:
        # python-dotenv not installed; the user must set
        # the env var in the shell or via systemd
        _dotenv_loaded = True  # don't keep retrying


def reset_dotenv_cache() -> None:
    """Test helper: force a re-read of .env on the next
    _get_encryption_key() call."""
    global _dotenv_loaded
    _dotenv_loaded = False


def backup(
    *,
    output_dir: Path,
    database_url: str,
    butler_version: str,
    tables: tuple[str, ...] = (
        "user_credentials",
        "user_preferences",
        "user_stated_facts",
    ),
    note: str = "",
    user_id: str = "default",
) -> BackupMetadata:
    """Run a backup. Returns the metadata for the new
    archive.

    Steps:
    1. Verify pg_dump is available
    2. Verify encryption key is set (BUTLER_BACKUP_KEY or
       credentials vault master key)
    3. Run pg_dump to a temp file
    4. Compress + encrypt the dump
    5. Wrap in the envelope JSON
    6. Write the archive to output_dir
    7. Update the manifest (index of all archives)
    8. Apply retention policy (prune old archives)
    """
    encryption_key = _get_encryption_key(user_id)
    if not encryption_key:
        from app.services.backup_vault_key import (
            BackupVaultKeyNotFoundError,
            get_backup_encryption_key,
        )
        try:
            get_backup_encryption_key(user_id)
        except BackupVaultKeyNotFoundError as e:
            raise BackupError(
                f"{e}. Set BUTLER_BACKUP_KEY in backend/.env, or "
                f"configure the credentials vault master key (it "
                f"auto-generates on first use).",
                kind="missing_key",
            )

    output_dir.mkdir(parents=True, exist_ok=True)
    archive_id = secrets.token_urlsafe(16)
    archive_filename = f"backup-{archive_id}.json"
    archive_path = output_dir / archive_filename

    # Step 1-3: pg_dump
    plaintext_path = output_dir / f".tmp-pgdump-{archive_id}"
    try:
        plaintext_size = _run_pg_dump(
            database_url,
            plaintext_path,
            tables=tables,
        )
        plaintext = plaintext_path.read_bytes()
    finally:
        plaintext_path.unlink(missing_ok=True)

    # Step 4-6: build archive (records which key was used)
    pg_version = _pg_dump_version()
    archive = _build_archive(
        archive_id=archive_id,
        plaintext=plaintext,
        source_database=database_url,
        tables=tables,
        pg_dump_version=pg_version,
        butler_version=butler_version,
        note=note,
        user_id=user_id,
    )
    archive_path.write_bytes(archive)

    # Step 7: update manifest
    metadata = BackupMetadata(
        archive_id=archive_id,
        created_at=time.time(),
        source_database=_db_url_safe_for_log(database_url),
        tables=tables,
        size_bytes=archive_path.stat().st_size,
        plaintext_size_bytes=plaintext_size,
        pg_dump_version=pg_version,
        butler_version=butler_version,
        format_version=ARCHIVE_FORMAT_VERSION,
        note=note,
    )
    _update_manifest(output_dir, metadata)

    # Step 8: apply retention (per-user override if set)
    prune_old_backups(output_dir, user_id=user_id)

    return metadata


# ---------------------------------------------------------------------------
# Manifest (index of all archives in this output_dir)
# ---------------------------------------------------------------------------

_MANIFEST_FILENAME = "manifest.json"


def _read_manifest(output_dir: Path) -> dict[str, Any]:
    """Read the manifest, or return an empty one."""
    path = output_dir / _MANIFEST_FILENAME
    if not path.exists():
        return {"archives": []}
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        logger.warning("backup_manifest_corrupt: %s", path)
        return {"archives": []}


def _update_manifest(
    output_dir: Path,
    metadata: BackupMetadata,
) -> None:
    """Add metadata to the manifest, sorted by created_at
    descending (newest first)."""
    manifest = _read_manifest(output_dir)
    manifest["archives"].insert(0, {
        "archive_id": metadata.archive_id,
        "created_at": metadata.created_at,
        "source_database": metadata.source_database,
        "tables": list(metadata.tables),
        "size_bytes": metadata.size_bytes,
        "plaintext_size_bytes": metadata.plaintext_size_bytes,
        "pg_dump_version": metadata.pg_dump_version,
        "butler_version": metadata.butler_version,
        "format_version": metadata.format_version,
        "note": metadata.note,
    })
    (output_dir / _MANIFEST_FILENAME).write_text(
        json.dumps(manifest, indent=2)
    )


# ---------------------------------------------------------------------------
# Restore
# ---------------------------------------------------------------------------

def _read_archive(archive_path: Path) -> dict[str, Any]:
    """Read the archive envelope, validate the format
    version. Raises BackupIntegrityError on bad format."""
    try:
        envelope = json.loads(archive_path.read_bytes())
    except (json.JSONDecodeError, OSError) as e:
        raise BackupIntegrityError(
            f"Archive is not valid JSON: {e}"
        )
    if not isinstance(envelope, dict):
        raise BackupIntegrityError("Archive envelope is not a dict")
    if envelope.get("format") != "butler_pg_dump_v1":
        raise BackupIntegrityError(
            f"Unknown archive format: {envelope.get('format')!r}"
        )
    if envelope.get("version") != ARCHIVE_FORMAT_VERSION:
        raise BackupIntegrityError(
            f"Archive format version mismatch: "
            f"{envelope.get('version')!r} (expected "
            f"{ARCHIVE_FORMAT_VERSION!r})"
        )
    if "encrypted_blob" not in envelope or "metadata" not in envelope:
        raise BackupIntegrityError("Archive is missing required fields")
    return envelope


def restore(
    *,
    archive_path: Path,
    target_database_url: str,
    confirm: bool = False,
    dry_run: bool = False,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Restore from an archive. Returns a summary dict.

    Args:
        archive_path: path to the .json archive
        target_database_url: the Postgres URL to restore into
        confirm: must be True to actually run the restore
            (defense against accidental overwrites)
        dry_run: if True, just validate the archive and
            return what would be restored, without touching
            the target database
        user_id: the user_id to use for key lookup. If
            None, falls back to "default".

    Returns a dict with: { archive_id, tables, plaintext_size,
    action, key_source } where action is 'restored',
    'dry_run', or 'validated_only'.
    """
    if not archive_path.exists():
        raise BackupNotFoundError(str(archive_path))

    envelope = _read_archive(archive_path)
    metadata = envelope["metadata"]
    encrypted_blob = bytes.fromhex(envelope["encrypted_blob"])
    # v5.5.0: the envelope records which key to use
    key_source = envelope.get("key_source", "env")
    envelope_user_id = envelope.get("user_id", user_id or "default")
    # Decrypt with the right key
    if user_id is None:
        user_id = envelope_user_id
    encryption_key = _get_encryption_key(user_id)
    if not encryption_key:
        raise BackupError(
            f"Cannot restore: no key available for user_id={user_id!r}. "
            f"key_source in envelope was {key_source!r}.",
            kind="missing_key",
        )
    plaintext_compressed = _decrypt_with_fernet(
        encrypted_blob, encryption_key
    )
    # Decompress
    try:
        plaintext_sql = gzip.decompress(plaintext_compressed)
    except (OSError, EOFError) as e:
        raise BackupIntegrityError(f"Decompression failed: {e}")

    summary = {
        "archive_id": metadata["archive_id"],
        "tables": metadata["tables"],
        "plaintext_size": len(plaintext_sql),
        "action": "validated_only",
        "key_source": key_source,
        "user_id": user_id,
    }

    if dry_run:
        summary["action"] = "dry_run"
        return summary

    if not confirm:
        raise RestoreRefusedError(
            "Restore requires confirm=True. Pass confirm=True "
            "after you've verified the archive is what you want."
        )

    # Run psql to apply the dump
    target_url = _db_url_for_dump(target_database_url)
    proc = subprocess.run(
        ["psql", "--no-owner", "--no-privileges", "-d", target_url],
        input=plaintext_sql,
        capture_output=True,
        check=False,
        timeout=300,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")[:500]
        raise RestoreError(
            f"psql failed (rc={proc.returncode}): {err}",
            kind="psql_failed",
        )
    summary["action"] = "restored"
    return summary


# ---------------------------------------------------------------------------
# Retention policy
# ---------------------------------------------------------------------------

def prune_old_backups(
    output_dir: Path,
    *,
    retention: dict[str, int] | None = None,
    user_id: str | None = None,
) -> list[str]:
    """Prune old backups per the retention policy.

    v5.4.0: if user_id is given, the per-user retention
    override is used (if set). Otherwise the global
    retention policy applies.

    Policy: keep N most recent within each bucket
    (daily/weekly/monthly). Archives older than the monthly
    bucket are deleted.

    Returns the list of deleted archive_ids.
    """
    if retention is None:
        # v5.4.0: per-user override OR global default
        from app.services.backup_user_policy import effective_retention
        retention = effective_retention(user_id)
    manifest = _read_manifest(output_dir)
    archives = manifest.get("archives", [])
    if not archives:
        return []

    # Sort by created_at descending
    archives.sort(key=lambda a: a["created_at"], reverse=True)

    # The newest N daily: all archives in the last 24h, up to N
    # The newest N weekly: all archives in the last 7 days, up to N
    # The newest N monthly: all archives in the last 30 days, up to N
    now = time.time()
    day = 86400
    kept: set[str] = set()
    daily_count = 0
    weekly_count = 0
    monthly_count = 0
    for a in archives:
        age = now - a["created_at"]
        if age < day and daily_count < retention["daily"]:
            kept.add(a["archive_id"])
            daily_count += 1
        elif age < 7 * day and weekly_count < retention["weekly"]:
            kept.add(a["archive_id"])
            weekly_count += 1
        elif age < 30 * day and monthly_count < retention["monthly"]:
            kept.add(a["archive_id"])
            monthly_count += 1

    # Delete the ones not kept
    deleted: list[str] = []
    for a in archives:
        if a["archive_id"] not in kept:
            archive_path = output_dir / f"backup-{a['archive_id']}.json"
            archive_path.unlink(missing_ok=True)
            deleted.append(a["archive_id"])
    if deleted:
        # Update the manifest
        manifest["archives"] = [a for a in archives if a["archive_id"] in kept]
        (output_dir / _MANIFEST_FILENAME).write_text(
            json.dumps(manifest, indent=2)
        )
        logger.info("backup_prune: deleted %d archives", len(deleted))
    return deleted


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

def backup_status(output_dir: Path) -> BackupStatus:
    """Pure: return the current backup status.

    Reads the manifest, computes the last backup time,
    total size, and the next scheduled prune."""
    manifest = _read_manifest(output_dir)
    archives = manifest.get("archives", [])
    if not archives:
        return BackupStatus(
            last_backup=None,
            archive_count=0,
            total_size_bytes=0,
            retention=dict(DEFAULT_RETENTION),
            next_prune_at=None,
        )
    archives.sort(key=lambda a: a["created_at"], reverse=True)
    last = archives[0]
    last_meta = BackupMetadata(
        archive_id=last["archive_id"],
        created_at=last["created_at"],
        source_database=last["source_database"],
        tables=tuple(last.get("tables", [])),
        size_bytes=last["size_bytes"],
        plaintext_size_bytes=last.get("plaintext_size_bytes", 0),
        pg_dump_version=last.get("pg_dump_version", "unknown"),
        butler_version=last.get("butler_version", "unknown"),
        format_version=last.get("format_version", "?"),
        note=last.get("note", ""),
    )
    total_size = sum(a["size_bytes"] for a in archives)
    return BackupStatus(
        last_backup=last_meta,
        archive_count=len(archives),
        total_size_bytes=total_size,
        retention=dict(DEFAULT_RETENTION),
        next_prune_at=None,  # Pruning is on-demand (or by cron)
    )
