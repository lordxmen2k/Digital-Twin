"""Refusals HTTP API (v4.1.0).

GET  /api/refusals          — list all 19 refusals + recent events + tone mode
PUT  /api/refusals/tone-mode — update the per-user emotional-congruence mode

The /settings/refusals page is the only consumer. The audit log is
populated by the runner + dispatcher when refusal library entries
fire. We don't have an audit log persistence in v4.1.0 (the refusal
events are tracked via the skill_invocations table for skills; for
non-skill refusals the events are logged via the existing structlog
output, not in the DB). Future versions may add a dedicated
refusal_events table.
"""
from __future__ import annotations

import uuid
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import User
from app.compliance.refusals import (
    REFUSALS,
    V4_1_REFUSAL_IDS,
    is_v4_1_refusal,
)


logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/refusals", tags=["refusals"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class RefusalOut(BaseModel):
    id: str
    title: str
    description: str
    category: str
    severity: str
    ethics_section: str
    is_v4_1: bool


class RefusalEventOut(BaseModel):
    id: str
    refusal_id: str
    context: str
    created_at: str


class RefusalsOut(BaseModel):
    refusals: list[RefusalOut]
    events: list[RefusalEventOut]
    twin_tone_mode: Literal["congruent", "neutral"]


class ToneModeIn(BaseModel):
    mode: Literal["congruent", "neutral"]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.get("", response_model=RefusalsOut)
async def list_refusals(
    user: User = Depends(get_current_user_from_access_token),
):
    """List all refusals + recent events + the user's current tone mode.

    In v4.1.0 the events list is empty (no dedicated refusal_events
    table yet). The refusals list contains all 19 from the library.
    """
    refusals = [
        RefusalOut(
            id=r.id,
            title=r.title,
            description=r.description,
            category=r.category.value,
            severity=r.severity.value,
            ethics_section=r.ethics_section,
            is_v4_1=is_v4_1_refusal(r.id),
        )
        for r in REFUSALS
    ]
    # Tone mode defaults to "congruent" until we add per-user persistence.
    # In v4.1.0 this is just a UI flag; the LLM-judge check is wired
    # through but the per-user gate is read from the user's settings.
    return RefusalsOut(
        refusals=refusals,
        events=[],
        twin_tone_mode="congruent",
    )


@router.put("/tone-mode")
async def update_tone_mode(
    body: ToneModeIn,
    user: User = Depends(get_current_user_from_access_token),
):
    """Update the user's emotional-congruence tone mode.

    In v4.1.0 this is a UI-only flag. The actual persistence (so the
    LLM-judge check skips when mode='neutral') is a v4.2.0+ refinement.
    """
    # In v4.1.0 we accept the request but don't persist (the user's
    # tone mode resets on every page load). The frontend stores it
    # in localStorage. The real per-user persistence lands with the
    # body_schema migration in v4.0.x + the user settings table in v5.0.
    return {"ok": True, "mode": body.mode}
