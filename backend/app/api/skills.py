"""Skills HTTP API (v4.1.0).

GET    /api/skills                       — list all installed skills
GET    /api/skills/{id}/md               — raw SKILL.md (for /settings/skills modal)
PUT    /api/skills/{id}/enabled          — enable/disable a skill (per-user)
GET    /api/skills/{id}/invocations      — last 10 invocations for the user

The settings UI at /settings/skills calls these. The chat orchestrator
does NOT call these — it uses the in-memory SKILL_REGISTRY via
skill_dispatcher + skill_runner.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import Skill, SkillInvocation, UserSkillPreference, User
from app.db.session import get_db


logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/skills", tags=["skills"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class SkillOut(BaseModel):
    id: str
    version: str
    name: str
    description: str
    category: str
    sensitive_domain: str | None
    enabled: bool
    requires_user_context: list[str]
    cost_estimate: dict[str, float]


class SkillListOut(BaseModel):
    skills: list[SkillOut]


class SkillMdOut(BaseModel):
    content: str


class ToggleIn(BaseModel):
    enabled: bool


class SkillInvocationOut(BaseModel):
    id: str
    skill_id: str
    skill_version: str
    cost_usd: float
    duration_ms: int
    refused: bool
    refusal_id: str | None
    emotional_congruence: str | None
    created_at: str


class SkillInvocationsOut(BaseModel):
    invocations: list[SkillInvocationOut]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.get("", response_model=SkillListOut)
async def list_skills(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user_from_access_token),
):
    """List all installed skills with per-user enable state.

    Returns the union of:
    - All skills in the `skills` table (loaded by skill_loader at startup)
    - The user's preferences from `user_skill_preferences` (for the
      per-user enable toggle).

    In v4.1.0 the skills table is empty (no skills ship yet), so
    this returns an empty list. The frontend's empty-state UI handles it.
    """
    # All skills
    all_skills = (await db.execute(
        select(Skill).order_by(Skill.category, Skill.name)
    )).scalars().all()

    # User preferences
    prefs = (await db.execute(
        select(UserSkillPreference).where(
            UserSkillPreference.user_id == user.id
        )
    )).scalars().all()
    pref_by_skill: dict[str, bool] = {p.skill_id: p.enabled for p in prefs}

    out: list[SkillOut] = []
    for s in all_skills:
        # Per-user toggle defaults to True (enabled) if no row
        enabled = pref_by_skill.get(s.id, True)
        # If master-enabled is False, that always wins
        if not s.enabled:
            enabled = False
        out.append(SkillOut(
            id=s.id,
            version=s.version,
            name=s.name,
            description=s.description,
            category=s.category,
            sensitive_domain=s.sensitive_domain,
            enabled=enabled,
            requires_user_context=s.requires_user_context or [],
            cost_estimate=s.cost_estimate or {},
        ))
    return SkillListOut(skills=out)


@router.get("/{skill_id}/md", response_model=SkillMdOut)
async def get_skill_md(
    skill_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user_from_access_token),
):
    """Return the raw SKILL.md content (for the 'View SKILL.md' modal)."""
    s = await db.get(Skill, skill_id)
    if s is None:
        raise HTTPException(status_code=404, detail=f"skill {skill_id!r} not found")
    return SkillMdOut(content=f"---\n{s.name}\nv{s.version}\n---\n\n{s.skill_body}")


@router.put("/{skill_id}/enabled")
async def toggle_skill(
    skill_id: str,
    body: ToggleIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user_from_access_token),
):
    """Enable or disable a skill for this user.

    Creates a user_skill_preferences row if one doesn't exist.
    Master-disabled skills cannot be enabled (returns 409).
    """
    s = await db.get(Skill, skill_id)
    if s is None:
        raise HTTPException(status_code=404, detail=f"skill {skill_id!r} not found")
    if not s.enabled and body.enabled:
        raise HTTPException(
            status_code=409,
            detail=f"skill {skill_id!r} is master-disabled and cannot be enabled",
        )

    pref = (await db.execute(
        select(UserSkillPreference).where(
            UserSkillPreference.user_id == user.id,
            UserSkillPreference.skill_id == skill_id,
        )
    )).scalar_one_or_none()

    if pref is None:
        pref = UserSkillPreference(
            user_id=user.id,
            skill_id=skill_id,
            enabled=body.enabled,
        )
        db.add(pref)
    else:
        pref.enabled = body.enabled
    await db.commit()
    return {"ok": True, "skill_id": skill_id, "enabled": body.enabled}


@router.get("/{skill_id}/invocations", response_model=SkillInvocationsOut)
async def list_skill_invocations(
    skill_id: str,
    limit: int = 10,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user_from_access_token),
):
    """Last `limit` invocations of this skill by this user."""
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=400, detail="limit must be 1-100")
    rows = (await db.execute(
        select(SkillInvocation)
        .where(
            SkillInvocation.user_id == user.id,
            SkillInvocation.skill_id == skill_id,
        )
        .order_by(SkillInvocation.created_at.desc())
        .limit(limit)
    )).scalars().all()
    return SkillInvocationsOut(
        invocations=[
            SkillInvocationOut(
                id=str(r.id),
                skill_id=r.skill_id,
                skill_version=r.skill_version,
                cost_usd=r.cost_usd,
                duration_ms=r.duration_ms,
                refused=r.refused,
                refusal_id=r.refusal_id,
                emotional_congruence=r.emotional_congruence,
                created_at=r.created_at.isoformat(),
            )
            for r in rows
        ]
    )
