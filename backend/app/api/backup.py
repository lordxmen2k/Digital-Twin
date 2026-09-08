"""HTTP API for backup / restore / status (v5.3.0).

Endpoints:
- POST /api/backup                  — trigger a backup
- GET  /api/backup/status           — backup status (last,
                                      count, size, retention)
- GET  /api/backup/list             — list all archives
- POST /api/backup/restore          — restore from an archive
                                      (confirm=true to actually
                                       run; default is dry-run)
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from app.services.backup import (
    BackupError,
    BackupNotFoundError,
    BackupDecryptionError,
    BackupIntegrityError,
    RestoreError,
    RestoreRefusedError,
    backup as run_backup,
    backup_status,
    restore as run_restore,
    prune_old_backups,
)


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/backup", tags=["backup"])


# ---------------------------------------------------------------------------
# Default backup directory
# ---------------------------------------------------------------------------

def _default_backup_dir() -> Path:
    """Read the backup directory from env, or fall back to
    ~/.butler/backups (single-user install default)."""
    raw = os.environ.get("BUTLER_BACKUP_DIR", "")
    if raw:
        return Path(raw)
    return Path.home() / ".butler" / "backups"


# ---------------------------------------------------------------------------
# POST /api/backup
# ---------------------------------------------------------------------------

@router.post("")
def trigger_backup(
    note: str = "",
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Run a backup. The encryption key must be set in the
    environment (BUTLER_BACKUP_KEY or BUTLER_MASTER_KEY).
    The Settings class re-exports the .env value to
    os.environ on startup; if for some reason the env var
    isn't set yet, _ensure_dotenv_loaded is called as a
    safety net."""
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        raise HTTPException(
            status_code=400,
            detail=(
                "DATABASE_URL is not set; the butler is in "
                "in-memory mode. Backups only apply to "
                "Postgres installs."
            ),
        )
    out_dir = Path(output_dir) if output_dir else _default_backup_dir()
    butler_version = os.environ.get("BUTLER_VERSION", "5.3.0")
    try:
        meta = run_backup(
            output_dir=out_dir,
            database_url=db_url,
            butler_version=butler_version,
            note=note,
        )
    except BackupError as e:
        raise HTTPException(status_code=500, detail=str(e))
    return {
        "archive_id": meta.archive_id,
        "size_bytes": meta.size_bytes,
        "plaintext_size_bytes": meta.plaintext_size_bytes,
        "tables": list(meta.tables),
        "pg_dump_version": meta.pg_dump_version,
        "created_at": meta.created_at,
    }


# ---------------------------------------------------------------------------
# GET /api/backup/status
# ---------------------------------------------------------------------------

@router.get("/status")
def get_backup_status(
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Return the current backup status: last backup, count,
    size, retention. Returns 200 even when there are no
    backups (last_backup=null)."""
    out_dir = Path(output_dir) if output_dir else _default_backup_dir()
    s = backup_status(out_dir)
    return {
        "last_backup": (
            {
                "archive_id": s.last_backup.archive_id,
                "created_at": s.last_backup.created_at,
                "size_bytes": s.last_backup.size_bytes,
                "plaintext_size_bytes": s.last_backup.plaintext_size_bytes,
                "tables": list(s.last_backup.tables),
                "pg_dump_version": s.last_backup.pg_dump_version,
                "butler_version": s.last_backup.butler_version,
                "note": s.last_backup.note,
            }
            if s.last_backup else None
        ),
        "archive_count": s.archive_count,
        "total_size_bytes": s.total_size_bytes,
        "retention": s.retention,
    }


# ---------------------------------------------------------------------------
# GET /api/backup/list
# ---------------------------------------------------------------------------

@router.get("/list")
def list_backups(
    output_dir: str | None = None,
) -> dict[str, Any]:
    """List all backups in the output_dir, newest first."""
    out_dir = Path(output_dir) if output_dir else _default_backup_dir()
    from app.services.backup import _read_manifest
    manifest = _read_manifest(out_dir)
    return {"archives": manifest.get("archives", [])}


# ---------------------------------------------------------------------------
# POST /api/backup/restore
# ---------------------------------------------------------------------------

@router.post("/restore")
def trigger_restore(
    archive_id: str,
    confirm: bool = False,
    target_database_url: str | None = None,
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Restore from an archive.

    confirm=False (default): dry run. Returns what would
    be restored without touching the target.
    confirm=True: actually runs psql.
    """
    out_dir = Path(output_dir) if output_dir else _default_backup_dir()
    archive_path = out_dir / f"backup-{archive_id}.json"
    target_url = target_database_url or os.environ.get("DATABASE_URL", "")
    if not target_url:
        raise HTTPException(
            status_code=400,
            detail="No target database URL provided.",
        )
    try:
        summary = run_restore(
            archive_path=archive_path,
            target_database_url=target_url,
            confirm=confirm,
            dry_run=not confirm,
        )
    except BackupNotFoundError:
        raise HTTPException(status_code=404, detail="Archive not found")
    except BackupDecryptionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except BackupIntegrityError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RestoreRefusedError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except RestoreError as e:
        raise HTTPException(status_code=500, detail=str(e))
    return summary


# ---------------------------------------------------------------------------
# POST /api/backup/prune
# ---------------------------------------------------------------------------

@router.post("/prune")
def trigger_prune(
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Apply the retention policy. Returns the list of
    deleted archive_ids."""
    out_dir = Path(output_dir) if output_dir else _default_backup_dir()
    deleted = prune_old_backups(out_dir)
    return {"deleted": deleted, "deleted_count": len(deleted)}
