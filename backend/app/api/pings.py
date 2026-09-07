"""Proactive pings HTTP API (v3.8.0).

GET  /api/pings                    — recent pings + next scheduled window
POST /api/pings/settings           — enable/disable + schedule
POST /api/pings/{id}/feedback      — +1 (👍) or -1 (👎)
POST /api/pings/refresh            — manual trigger (admin / test only)

The scheduler itself runs in the background (PingsScheduler in
services/pings_scheduler.py). The API here is just the
user-facing surface.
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
from app.db.models import Ping, PingsSchedule, User
from app.db.session import get_db
from app.services.pings import (
    MAX_PINGS_PER_WEEK,
    current_iso_week,
)

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/pings", tags=["pings"])


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------
class SettingsUpdate(BaseModel):
    enabled: bool | None = None
    preferred_day_of_week: int | None = Field(default=None, ge=0, le=6)
    preferred_hour: int | None = Field(default=None, ge=0, le=23)
    timezone: str | None = None


class FeedbackRequest(BaseModel):
    feedback: int = Field(..., ge=-1, le=1)  # +1 = 👍, -1 = 👎


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
async def _get_or_create_schedule(db: AsyncSession, user_id: uuid.UUID) -> PingsSchedule:
    """Get the user's schedule, creating a default one if missing."""
    sched = (await db.execute(
        select(PingsSchedule).where(PingsSchedule.user_id == user_id)
    )).scalar_one_or_none()
    if not sched:
        sched = PingsSchedule(user_id=user_id)
        db.add(sched)
        await db.commit()
        await db.refresh(sched)
    return sched


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
@router.get("/settings")
async def get_settings(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sched = await _get_or_create_schedule(db, user.id)
    return {
        "enabled": bool(sched.enabled),
        "preferred_day_of_week": sched.preferred_day_of_week,
        "preferred_hour": sched.preferred_hour,
        "timezone": sched.timezone,
        "adaptation_level": sched.adaptation_level,
        "max_pings_per_week": MAX_PINGS_PER_WEEK,
        "iso_week_now": current_iso_week(),
    }


@router.post("/settings")
async def update_settings(
    body: SettingsUpdate,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sched = await _get_or_create_schedule(db, user.id)
    if body.enabled is not None:
        sched.enabled = bool(body.enabled)
    if body.preferred_day_of_week is not None:
        sched.preferred_day_of_week = body.preferred_day_of_week
    if body.preferred_hour is not None:
        sched.preferred_hour = body.preferred_hour
    if body.timezone is not None:
        sched.timezone = body.timezone[:50]
    await db.commit()
    await db.refresh(sched)
    logger.info(
        "pings.settings_updated",
        user_id=str(user.id),
        enabled=sched.enabled,
        day=sched.preferred_day_of_week,
        hour=sched.preferred_hour,
    )
    return {
        "enabled": bool(sched.enabled),
        "preferred_day_of_week": sched.preferred_day_of_week,
        "preferred_hour": sched.preferred_hour,
        "timezone": sched.timezone,
        "adaptation_level": sched.adaptation_level,
    }


# ---------------------------------------------------------------------------
# Pings list + feedback
# ---------------------------------------------------------------------------
@router.get("")
async def list_pings(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
    limit: int = 10,
) -> dict[str, Any]:
    pings_list = list((await db.execute(
        select(Ping)
        .where(Ping.user_id == user.id)
        .order_by(Ping.sent_at.desc())
        .limit(min(limit, 50))
    )).scalars().all())
    return {
        "iso_week_now": current_iso_week(),
        "pings": [
            {
                "id": str(p.id),
                "text": p.text,
                "reason": p.reason,
                "iso_week": p.iso_week,
                "sent_at": p.sent_at.isoformat() if p.sent_at else None,
                "feedback": p.feedback,
                "user_replied_at": p.user_replied_at.isoformat() if p.user_replied_at else None,
            }
            for p in pings_list
        ],
    }


@router.post("/{ping_id}/feedback")
async def submit_feedback(
    ping_id: uuid.UUID,
    body: FeedbackRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Submit 👍/👎 for a ping. The feedback updates the
    adaptation level by ±10%, capped at [0, 1]."""
    if body.feedback not in (-1, 1):
        raise HTTPException(status_code=400, detail="feedback must be 1 (👍) or -1 (👎)")
    from app.services.pings import apply_feedback
    ping = (await db.execute(
        select(Ping).where(
            Ping.id == ping_id,
            Ping.user_id == user.id,
        )
    )).scalar_one_or_none()
    if not ping:
        raise HTTPException(status_code=404, detail="Ping not found")
    ping.feedback = body.feedback
    ping.feedback_at = datetime.now(timezone.utc)
    # Update the schedule's adaptation level
    sched = await _get_or_create_schedule(db, user.id)
    sched.adaptation_level = apply_feedback(
        current_level=sched.adaptation_level,
        feedback=body.feedback,
    )
    sched.last_feedback_at = datetime.now(timezone.utc)
    await db.commit()
    logger.info(
        "pings.feedback",
        user_id=str(user.id),
        ping_id=str(ping_id),
        feedback=body.feedback,
        new_adaptation=sched.adaptation_level,
    )
    return {
        "recorded": True,
        "new_adaptation_level": sched.adaptation_level,
    }
