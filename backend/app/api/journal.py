"""Journal HTTP API (v3.3.0).

The journal is a private, opt-in space for the user to record
thoughts. It is NOT a conversation with the twin.

GET    /api/journal                    — list entries (newest first)
POST   /api/journal                    — create a new entry
GET    /api/journal/{id}               — get a single entry
PATCH  /api/journal/{id}               — update text/mood/tags
DELETE /api/journal/{id}               — soft-archive
POST   /api/journal/{id}/use-in-video  — mark for next video

GET    /api/journal/settings           — get journal_enabled + journal_in_video
POST   /api/journal/settings           — update journal settings

All endpoints require auth. The journal is OFF by default; the
user must explicitly enable it before any entries are accepted.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import Twin, User
from app.db.session import get_db
from app.services import journal as journal_svc

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/journal", tags=["journal"])


# ---------------------------------------------------------------------------
# Request / response shapes
# ---------------------------------------------------------------------------
class JournalEntryCreate(BaseModel):
    text: str = Field(default="", max_length=10_000)
    mood: str | None = Field(default=None, max_length=20)
    tags: list[str] = Field(default_factory=list, max_length=20)
    audio_path: str | None = Field(default=None, max_length=500)
    audio_duration_s: float | None = None


class JournalEntryUpdate(BaseModel):
    text: str | None = Field(default=None, max_length=10_000)
    mood: str | None = Field(default=None, max_length=20)
    tags: list[str] | None = None


class JournalSettingsUpdate(BaseModel):
    enabled: bool | None = None
    in_video: bool | None = None


# ---------------------------------------------------------------------------
# Settings endpoints (the enable/disable gate)
# ---------------------------------------------------------------------------
@router.get("/settings")
async def get_journal_settings(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    twin = (await db.execute(
        select(Twin).where(Twin.user_id == user.id)
    )).scalar_one_or_none()
    if not twin:
        return {"enabled": False, "in_video": False, "exists": False}
    return {
        "enabled": bool(twin.journal_enabled),
        "in_video": bool(twin.journal_in_video),
        "exists": True,
    }


@router.post("/settings")
async def update_journal_settings(
    body: JournalSettingsUpdate,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    twin = (await db.execute(
        select(Twin).where(Twin.user_id == user.id)
    )).scalar_one_or_none()
    if not twin:
        raise HTTPException(status_code=404, detail="No twin found; complete onboarding first")
    if body.enabled is not None:
        twin.journal_enabled = bool(body.enabled)
    if body.in_video is not None:
        # The in_video flag requires the journal to be enabled. We do
        # NOT auto-enable here; the user must do it explicitly. This
        # is the dark-pattern guard — don't let "I want the video
        # hook" silently turn on the whole journal.
        if body.in_video and not twin.journal_enabled:
            raise HTTPException(
                status_code=400,
                detail="Enable the journal first before opting into video narration.",
            )
        twin.journal_in_video = bool(body.in_video)
    await db.commit()
    await db.refresh(twin)
    return {
        "enabled": bool(twin.journal_enabled),
        "in_video": bool(twin.journal_in_video),
    }


# ---------------------------------------------------------------------------
# Entry endpoints
# ---------------------------------------------------------------------------
@router.get("")
async def list_journal_entries(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
    limit: int = 30,
    include_archived: bool = False,
    tag: str | None = None,
    mood: str | None = None,
) -> dict[str, Any]:
    """List the user's journal entries, newest first."""
    if not journal_svc.is_journal_enabled(user):
        return {"enabled": False, "entries": [], "count": 0}
    entries = await journal_svc.list_entries(
        db, user, limit=min(limit, 100),
        include_archived=include_archived,
        tag=tag, mood=mood,
    )
    return {
        "enabled": True,
        "entries": [journal_svc.to_response_dict(e) for e in entries],
        "count": len(entries),
    }


@router.post("")
async def create_journal_entry(
    body: JournalEntryCreate,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Create a new journal entry. The journal must be enabled."""
    if not journal_svc.is_journal_enabled(user):
        raise HTTPException(
            status_code=400,
            detail="Journal is not enabled. Enable it via /api/journal/settings first.",
        )
    if not body.text.strip() and not body.audio_path:
        raise HTTPException(
            status_code=400,
            detail="Entry must have text or audio.",
        )
    entry = await journal_svc.create_entry(
        db, user,
        text=body.text,
        audio_path=body.audio_path,
        audio_duration_s=body.audio_duration_s,
        mood=body.mood,
        tags=body.tags,
    )
    if not entry:
        # Belt + suspenders: the gate check above should have caught this
        raise HTTPException(status_code=400, detail="Could not create entry")
    logger.info("journal.entry_created", user_id=str(user.id), entry_id=str(entry.id))
    return journal_svc.to_response_dict(entry)


@router.get("/{entry_id}")
async def get_journal_entry(
    entry_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    entry = await journal_svc.get_entry(db, user, entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")
    return journal_svc.to_response_dict(entry)


@router.patch("/{entry_id}")
async def update_journal_entry(
    entry_id: uuid.UUID,
    body: JournalEntryUpdate,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    entry = await journal_svc.update_entry(
        db, user, entry_id,
        text=body.text,
        mood=body.mood,
        tags=body.tags,
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")
    return journal_svc.to_response_dict(entry)


@router.delete("/{entry_id}")
async def archive_journal_entry(
    entry_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ok = await journal_svc.archive_entry(db, user, entry_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"archived": True, "id": str(entry_id)}


@router.post("/{entry_id}/use-in-video")
async def mark_entry_for_video(
    entry_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Mark this entry as the next-morning video hook. The user
    must have journal_in_video enabled."""
    if not journal_svc.is_journal_enabled(user):
        raise HTTPException(
            status_code=400,
            detail="Journal is not enabled.",
        )
    twin = (await db.execute(
        select(Twin).where(Twin.user_id == user.id)
    )).scalar_one()
    if not twin.journal_in_video:
        raise HTTPException(
            status_code=400,
            detail="journal_in_video is not enabled. Enable it via /api/journal/settings.",
        )
    ok = await journal_svc.mark_for_video(db, user, entry_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"marked": True, "id": str(entry_id)}
