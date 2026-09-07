"""Persona-mode HTTP API (v3.2.0).

GET  /api/persona-mode             — current mode + descriptions of all
POST /api/persona-mode             — change mode (body: {"mode": "focused"})

The mode is a twin-level setting (not per-conversation as the
working title suggested — see SPEC_V3_PRIVATE_SUITE.md section 2
for the rationale: per-conversation is over-engineered for v3.2.0
and most users want it to persist across the whole chat).

Auth: requires a valid access-token cookie.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import Twin, User
from app.db.session import get_db
from app.services.persona_modes import (
    DEFAULT_MODE,
    is_valid_mode,
    list_modes,
    normalize_mode,
)

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/persona-mode", tags=["persona-mode"])

PersonaMode = Literal["default", "focused", "playful", "sincere"]


class PersonaModeResponse(BaseModel):
    mode: str
    changed_at: str | None
    available_modes: list[dict[str, str]]


class PersonaModeUpdate(BaseModel):
    mode: str = Field(..., description="One of: default, focused, playful, sincere")


@router.get("", response_model=PersonaModeResponse)
async def get_persona_mode(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> PersonaModeResponse:
    """Return the current mode + descriptions of all available modes."""
    twin = (await db.execute(
        select(Twin).where(Twin.user_id == user.id)
    )).scalar_one_or_none()
    if not twin:
        raise HTTPException(status_code=404, detail="No twin found; complete onboarding first")
    return PersonaModeResponse(
        mode=normalize_mode(twin.persona_mode),
        changed_at=twin.persona_mode_changed_at.isoformat() if twin.persona_mode_changed_at else None,
        available_modes=list_modes(),
    )


@router.post("", response_model=PersonaModeResponse)
async def set_persona_mode(
    body: PersonaModeUpdate,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> PersonaModeResponse:
    """Set the persona mode. Reverts to 'default' if the value is unknown."""
    if not is_valid_mode(body.mode):
        # Don't 400 — just log and coerce. The user can see what got set
        # via the response. This is friendlier than refusing a typo.
        logger.warning(
            "persona_mode.invalid_value",
            user_id=str(user.id),
            attempted=body.mode,
        )
        new_mode = DEFAULT_MODE
    else:
        new_mode = body.mode

    twin = (await db.execute(
        select(Twin).where(Twin.user_id == user.id)
    )).scalar_one_or_none()
    if not twin:
        raise HTTPException(status_code=404, detail="No twin found; complete onboarding first")

    twin.persona_mode = new_mode
    twin.persona_mode_changed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(twin)

    logger.info(
        "persona_mode.changed",
        user_id=str(user.id),
        new_mode=new_mode,
    )

    return PersonaModeResponse(
        mode=new_mode,
        changed_at=twin.persona_mode_changed_at.isoformat() if twin.persona_mode_changed_at else None,
        available_modes=list_modes(),
    )
