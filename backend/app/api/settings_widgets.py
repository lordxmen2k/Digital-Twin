"""Settings widget API (v5.4.0).

v5.4.0 ships 3 settings-page widgets:
1. Backup status — last backup, count, size, retention,
   "Backup now" button, "Restore from archive" picker
2. Shared cache status — backend (in-memory or Redis),
   hit rate, size, "Clear cache" button
3. OAuth clients — registered clients per service, with
   "Register" / "Re-register" / "Use manual setup" buttons

These are GET endpoints that return data for the
/settings page; the POST endpoints (backup, restore,
register, clear cache) live in their respective modules.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/settings", tags=["settings"])


# ---------------------------------------------------------------------------
# Backup status widget
# ---------------------------------------------------------------------------

@router.get("/backup/widget")
def backup_widget(
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Return the data needed to render the backup status
    widget on /settings.

    Returns: { configured, has_key, last_backup_age_seconds,
    last_backup_age_human, archive_count, total_size_bytes,
    total_size_human, retention }"""
    db_url = os.environ.get("DATABASE_URL", "")
    from app.services.backup import (
        _get_encryption_key,
        backup_status,
    )
    key = _get_encryption_key()
    out_dir = Path(output_dir) if output_dir else _default_backup_dir()
    s = backup_status(out_dir)
    last = s.last_backup
    if last is None:
        age_seconds = None
        age_human = "never"
    else:
        import time
        age_seconds = int(time.time() - last.created_at)
        age_human = _format_age(age_seconds)
    return {
        "configured": bool(db_url) and bool(key),
        "has_key": bool(key),
        "database_url_set": bool(db_url),
        "last_backup_age_seconds": age_seconds,
        "last_backup_age_human": age_human,
        "archive_count": s.archive_count,
        "total_size_bytes": s.total_size_bytes,
        "total_size_human": _format_bytes(s.total_size_bytes),
        "retention": s.retention,
        "output_dir": str(out_dir),
    }


def _default_backup_dir() -> Path:
    raw = os.environ.get("BUTLER_BACKUP_DIR", "")
    if raw:
        return Path(raw)
    return Path.home() / ".butler" / "backups"


def _format_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024 * 1024 * 1024:
        return f"{n / (1024 * 1024):.1f} MB"
    return f"{n / (1024 * 1024 * 1024):.1f} GB"


def _format_age(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


# ---------------------------------------------------------------------------
# Shared cache status widget
# ---------------------------------------------------------------------------

@router.get("/cache/widget")
def cache_widget() -> dict[str, Any]:
    """Return the data needed to render the cache status
    widget on /settings.

    Returns: { backend, is_connected, stats, size, hit_rate }
    """
    from app.services.shared_cache import get_shared_cache
    cache = get_shared_cache()
    stats = cache.stats()
    return {
        "backend": stats.get("backend", "unknown"),
        "is_connected": cache.is_connected(),
        "stats": stats,
    }


# ---------------------------------------------------------------------------
# OAuth client registration widget
# ---------------------------------------------------------------------------

@router.get("/oauth-clients/widget")
def oauth_clients_widget() -> dict[str, Any]:
    """Return the data needed to render the OAuth clients
    widget on /settings.

    For each integration service, returns: { service_id,
    display_name, registration_method, client_id_configured,
    client_secret_configured }.
    """
    from compliance.integrations import INTEGRATION_REGISTRY
    from app.services.oauth_dynamic_registration import (
        REGISTRATION_METADATA,
    )
    out = []
    for spec in INTEGRATION_REGISTRY:
        meta = REGISTRATION_METADATA.get(spec.service_id, {})
        method = meta.get("method", "manual")
        instructions = meta.get("instructions", [])
        # Check what's set in the env
        env_var_map = {
            "spotify": "SPOTIFY_CLIENT_ID",
            "strava": "STRAVA_CLIENT_ID",
            "pocket": "POCKET_CONSUMER_KEY",
            "notion": None,  # personal token
            "todoist": None,  # personal token
        }
        env_var_id = env_var_map.get(spec.service_id)
        env_var_secret = {
            "spotify": "SPOTIFY_CLIENT_SECRET",
            "strava": "STRAVA_CLIENT_SECRET",
            "pocket": None,
        }.get(spec.service_id)
        client_id = (
            os.environ.get(env_var_id, "") if env_var_id else ""
        )
        client_secret = (
            os.environ.get(env_var_secret, "") if env_var_secret else ""
        )
        out.append({
            "service_id": spec.service_id,
            "display_name": spec.display_name,
            "registration_method": method,
            "supports_oauth": spec.uses_oauth,
            "client_id_configured": bool(client_id),
            "client_secret_configured": bool(client_secret) if spec.uses_oauth else None,
            "client_id_preview": (
                client_id[:8] + "..." if client_id and len(client_id) > 8 else client_id
            ),
            "instructions": instructions if method == "manual" else [],
        })
    return {"services": out}


# ---------------------------------------------------------------------------
# Per-user retention widget
# ---------------------------------------------------------------------------

@router.get("/retention/widget")
def retention_widget(user_id: str = "default") -> dict[str, Any]:
    """Return the data needed to render the retention
    settings widget."""
    from app.services.backup_user_policy import (
        DEFAULT_RETENTION,
        MIN_RETENTION,
        MAX_RETENTION,
        get_retention_store,
    )
    store = get_retention_store()
    current = store.get_or_default(user_id)
    return {
        "current": current,
        "default": DEFAULT_RETENTION,
        "min": MIN_RETENTION,
        "max": MAX_RETENTION,
    }


@router.put("/retention")
def set_retention(
    user_id: str = "default",
    daily: int = 7,
    weekly: int = 4,
    monthly: int = 3,
) -> dict[str, Any]:
    """Set the per-user retention override."""
    from app.services.backup_user_policy import (
        UserRetentionPolicy,
        validate_retention,
        get_retention_store,
        RetentionPolicyError,
    )
    try:
        retention = validate_retention({
            "daily": daily, "weekly": weekly, "monthly": monthly
        })
    except RetentionPolicyError as e:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid retention: {e}",
        )
    store = get_retention_store()
    store.set(UserRetentionPolicy(
        user_id=user_id,
        daily=retention["daily"],
        weekly=retention["weekly"],
        monthly=retention["monthly"],
    ))
    return {"ok": True, "retention": retention}


@router.delete("/retention")
def clear_retention(user_id: str = "default") -> dict[str, Any]:
    """Clear the per-user retention override (revert to
    the global default)."""
    from app.services.backup_user_policy import get_retention_store
    store = get_retention_store()
    cleared = store.clear(user_id)
    return {"cleared": cleared}
