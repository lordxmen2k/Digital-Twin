"""HTTP API endpoints for the Look feature (v2.1.0).

These endpoints are the web frontend's equivalent of the Telegram
bot's /look command. They let the user:
- See the current canonical look (metadata + base64 image)
- Trigger a 4-candidate grid generation
- Pick one of the candidates
- Clear the canonical

The image bytes are returned base64-encoded in JSON for simplicity.
The frontend is small enough that this is fine; if we ever ship
mobile apps, this endpoint should return a URL to a CDN-served
asset instead.
"""
from __future__ import annotations

import base64
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import Twin, TwinLookAsset, User
from app.db.session import get_db
from app.services.look import (
    AGE_RANGE_OPTIONS,
    GENDER_PRESENTATION_OPTIONS,
    LookPickAttributes,
    LookRateLimitedError,
    LookService,
    STYLE_VIBE_OPTIONS,
    get_look_service,
)

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/look", tags=["look"])


# ---------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------
class LookOptionsResponse(BaseModel):
    """The picker options exposed to the user."""
    gender_presentations: list[str]
    age_ranges: list[str]
    style_vibes: list[str]
    # Per-day regen cap (so the frontend can show 'X/5 today' if it wants)
    regen_daily_cap: int


class LookCurrentResponse(BaseModel):
    """The user's current canonical look, if any."""
    has_look: bool
    style_prompt: str | None = None
    chosen_at: str | None = None  # ISO timestamp
    image_base64: str | None = None  # PNG bytes
    image_mime: str = "image/png"


class LookGenerateRequest(BaseModel):
    gender_presentation: str = Field(..., min_length=1, max_length=50)
    age_range: str = Field(..., min_length=1, max_length=20)
    style_vibe: str = Field(..., min_length=1, max_length=100)
    free_text: str = Field(default="", max_length=200)


class LookCandidate(BaseModel):
    index: int  # 0..3 (A..D)
    asset_id: str
    image_base64: str
    image_mime: str = "image/png"


class LookGenerateResponse(BaseModel):
    candidates: list[LookCandidate]
    style_prompt: str
    regens_remaining_today: int  # for the frontend to disable the regen button


class LookPickRequest(BaseModel):
    asset_id: str


class LookClearResponse(BaseModel):
    cleared: bool


# ---------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------
@router.get("/options", response_model=LookOptionsResponse)
async def get_options() -> LookOptionsResponse:
    """Return the picker option lists. Static, no auth required so the
    onboarding wizard can fetch them before signup. (They're not
    sensitive — they're just enum values.)"""
    from app.services.look import LOOK_REGEN_DAILY_CAP
    return LookOptionsResponse(
        gender_presentations=GENDER_PRESENTATION_OPTIONS,
        age_ranges=AGE_RANGE_OPTIONS,
        style_vibes=STYLE_VIBE_OPTIONS,
        regen_daily_cap=LOOK_REGEN_DAILY_CAP,
    )


@router.get("/current", response_model=LookCurrentResponse)
async def get_current(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> LookCurrentResponse:
    """Return the user's current canonical look. If no look is set,
    has_look=False and the image is null.
    """
    twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()
    if not twin.look_canonical_path:
        return LookCurrentResponse(has_look=False)
    look = get_look_service()
    ref_bytes = await look.get_reference_bytes(db, user)
    if not ref_bytes:
        return LookCurrentResponse(has_look=False)
    return LookCurrentResponse(
        has_look=True,
        style_prompt=twin.look_style_prompt,
        chosen_at=twin.look_chosen_at.isoformat() if twin.look_chosen_at else None,
        image_base64=base64.b64encode(ref_bytes).decode("ascii"),
    )


@router.post("/generate", response_model=LookGenerateResponse)
async def generate_grid(
    req: LookGenerateRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> LookGenerateResponse:
    """Generate a 4-candidate grid from the user's pick attributes.
    Subject to the per-day regeneration cap.
    """
    # Validate the attributes against the allowed options
    if req.gender_presentation not in GENDER_PRESENTATION_OPTIONS:
        raise HTTPException(400, f"Invalid gender_presentation: {req.gender_presentation}")
    if req.age_range not in AGE_RANGE_OPTIONS:
        raise HTTPException(400, f"Invalid age_range: {req.age_range}")
    if req.style_vibe not in STYLE_VIBE_OPTIONS:
        raise HTTPException(400, f"Invalid style_vibe: {req.style_vibe}")

    look = get_look_service()
    attrs = LookPickAttributes(
        gender_presentation=req.gender_presentation,
        age_range=req.age_range,
        style_vibe=req.style_vibe,
        free_text=req.free_text,
    )
    try:
        grid = await look.generate_grid(db, user, attrs)
    except LookRateLimitedError as e:
        raise HTTPException(429, str(e))
    except Exception as e:
        logger.error("look_generate_failed", error=str(e))
        raise HTTPException(500, "Failed to generate look grid")

    # How many regens remaining today (5 - used)
    from app.services.look import LOOK_REGEN_DAILY_CAP
    today_count = await look._count_today_assets(db, user.id)
    remaining = max(0, LOOK_REGEN_DAILY_CAP - today_count)

    candidates = [
        LookCandidate(
            index=i,
            asset_id=asset_id,
            image_base64=base64.b64encode(c.image_bytes).decode("ascii"),
        )
        for i, (c, asset_id) in enumerate(zip(grid.candidates, grid.asset_ids))
    ]
    return LookGenerateResponse(
        candidates=candidates,
        style_prompt=grid.style_prompt,
        regens_remaining_today=remaining,
    )


@router.post("/pick", response_model=LookCurrentResponse)
async def pick_candidate(
    req: LookPickRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> LookCurrentResponse:
    """User picked one of the candidates from a previous /generate call.
    Promote it to canonical, archive any previous canonical, return the
    new current state.
    """
    look = get_look_service()
    try:
        await look.select_look(db, user, req.asset_id)
    except ValueError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        logger.error("look_pick_failed", error=str(e))
        raise HTTPException(500, "Failed to save pick")

    # Re-fetch the now-current state
    return await get_current(user=user, db=db)


@router.post("/clear", response_model=LookClearResponse)
async def clear_look(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> LookClearResponse:
    """Wipe the canonical look. Image gen falls back to no-reference."""
    look = get_look_service()
    try:
        await look.clear_look(db, user)
    except Exception as e:
        logger.error("look_clear_failed", error=str(e))
        raise HTTPException(500, "Failed to clear look")
    return LookClearResponse(cleared=True)
