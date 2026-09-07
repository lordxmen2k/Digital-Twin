"""Style mirror HTTP API (v3.7.0).

GET  /api/style-mirror           — get current settings + last profile
POST /api/style-mirror           — toggle the feature
POST /api/style-mirror/refresh   — manually trigger a profile update
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import Twin, User
from app.db.session import get_db
from app.services.voice_style_mirror import (
    MIRRORED_FEATURES,
    NOT_MIRRORED_FEATURES,
    build_mirror_instruction,
    compute_weekly_profile,
)

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/style-mirror", tags=["style-mirror"])


class ToggleRequest(BaseModel):
    enabled: bool


@router.get("")
async def get_style_mirror(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    twin = (await db.execute(
        select(Twin).where(Twin.user_id == user.id)
    )).scalar_one_or_none()
    if not twin:
        raise HTTPException(status_code=404, detail="No twin found")
    return {
        "enabled": bool(twin.style_mirror_enabled),
        "last_profile": twin.last_style_profile,
        "mirrored_features": sorted(MIRRORED_FEATURES),
        "not_mirrored_features": sorted(NOT_MIRRORED_FEATURES),
        "what_this_does": (
            "When enabled, the twin lightly mirrors 5 aspects of your style: "
            "catches, sentence length, punctuation, emoji usage, formality. "
            "It does NOT mirror your voice, pronunciation, distinctive humor, "
            "or amplify profanity."
        ),
    }


@router.post("")
async def set_style_mirror(
    body: ToggleRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    twin = (await db.execute(
        select(Twin).where(Twin.user_id == user.id)
    )).scalar_one_or_none()
    if not twin:
        raise HTTPException(status_code=404, detail="No twin found")
    twin.style_mirror_enabled = bool(body.enabled)
    await db.commit()
    await db.refresh(twin)
    logger.info("style_mirror.toggled", user_id=str(user.id), enabled=body.enabled)
    return {
        "enabled": bool(twin.style_mirror_enabled),
        "last_profile": twin.last_style_profile,
    }


@router.post("/refresh")
async def refresh_profile(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Manually trigger a profile update from the last 50 turns.
    Normally this happens weekly; this endpoint forces it now."""
    twin = (await db.execute(
        select(Twin).where(Twin.user_id == user.id)
    )).scalar_one_or_none()
    if not twin:
        raise HTTPException(status_code=404, detail="No twin found")
    if not twin.style_mirror_enabled:
        raise HTTPException(
            status_code=400,
            detail="Style mirror is not enabled. Enable it first.",
        )
    # Load the last 50 user turns
    from app.db.models import Turn
    from sqlalchemy import desc
    turns = list((await db.execute(
        select(Turn).where(
            Turn.conversation.has(user_id=user.id),
        ).order_by(desc(Turn.created_at)).limit(50)
    )).scalars().all())
    user_texts = [t.user_text for t in turns if t.user_text]
    profile = compute_weekly_profile(user_texts)
    twin.last_style_profile = {
        "avg_sentence_length": profile.avg_sentence_length,
        "period_rate": profile.period_rate,
        "exclamation_rate": profile.exclamation_rate,
        "emoji_per_turn": profile.emoji_per_turn,
        "formality_score": profile.formality_score,
        "catch_phrase_rate": profile.catch_phrase_rate,
        "sample_size": profile.sample_size,
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.commit()
    instruction = build_mirror_instruction(profile)
    return {
        "profile": twin.last_style_profile,
        "sample_size": profile.sample_size,
        "instruction_preview": instruction[:200] if instruction else "",
    }
