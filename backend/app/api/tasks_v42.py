"""v4.2.0 HTTP API: tasks, flows, goals, proposals.

GET    /api/v42/tasks                — list background tasks
POST   /api/v42/tasks/{id}/cancel    — cancel a task
GET    /api/v42/flows                — list proactive flows
POST   /api/v42/flows/{id}/pause     — pause a flow
GET    /api/v42/goals                — list active goals
POST   /api/v42/goals                — add a goal
GET    /api/v42/proposals            — list pending skill proposals
POST   /api/v42/proposals/{id}/accept — accept a proposal
POST   /api/v42/proposals/{id}/reject — reject a proposal

The settings UI at /settings/tasks, /settings/flows, /settings/goals,
/settings/proposals call these. The chat orchestrator and bot commands
do NOT call these — they hit the DB directly.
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
from app.db.models import (
    Goal,
    ProactiveFlow,
    SkillProposal,
    Task,
    User,
)
from app.db.session import get_db


logger = structlog.get_logger(__name__)


router = APIRouter(prefix="/api/v42", tags=["v42"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class TaskOut(BaseModel):
    id: str
    skill_id: str
    state: str
    error: str | None
    cost_usd: float
    token_count: int
    duration_ms: int
    created_at: str
    started_at: str | None
    finished_at: str | None


class TaskListOut(BaseModel):
    tasks: list[TaskOut]


class FlowOut(BaseModel):
    id: str
    trigger: str
    state: str
    messages_sent: int
    paused: bool
    created_at: str
    finished_at: str | None


class FlowListOut(BaseModel):
    flows: list[FlowOut]


class GoalOut(BaseModel):
    id: str
    title: str
    description: str | None
    why_matters: str | None
    state: str
    created_at: str


class GoalIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    why_matters: str | None = Field(default=None, max_length=2000)


class GoalListOut(BaseModel):
    goals: list[GoalOut]


class ProposalOut(BaseModel):
    id: str
    rationale: str
    evidence_count: int
    target_skill_id: str | None
    diff_text: str | None
    state: str
    created_at: str


class ProposalListOut(BaseModel):
    proposals: list[ProposalOut]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/tasks", response_model=TaskListOut)
async def list_tasks(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """List the user's last 20 background tasks."""
    rows = (await db.execute(
        select(Task).where(Task.user_id == user.id)
        .order_by(Task.created_at.desc()).limit(20)
    )).scalars().all()
    return TaskListOut(tasks=[
        TaskOut(
            id=str(t.id), skill_id=t.skill_id, state=t.state, error=t.error,
            cost_usd=t.cost_usd, token_count=t.token_count, duration_ms=t.duration_ms,
            created_at=t.created_at.isoformat() if t.created_at else "",
            started_at=t.started_at.isoformat() if t.started_at else None,
            finished_at=t.finished_at.isoformat() if t.finished_at else None,
        ) for t in rows
    ])


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Cancel a background task."""
    t = (await db.execute(
        select(Task).where(Task.id == task_id, Task.user_id == user.id)
    )).scalar_one_or_none()
    if t is None:
        raise HTTPException(status_code=404, detail="task not found")
    if t.state in ("done", "failed", "cancelled", "expired"):
        raise HTTPException(status_code=400, detail=f"task already {t.state}")
    t.state = "cancelled"
    t.finished_at = datetime.now(timezone.utc)
    await db.commit()
    return {"ok": True, "task_id": str(t.id), "state": t.state}


@router.get("/flows", response_model=FlowListOut)
async def list_flows(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """List the user's last 20 proactive flows."""
    rows = (await db.execute(
        select(ProactiveFlow).where(ProactiveFlow.user_id == user.id)
        .order_by(ProactiveFlow.created_at.desc()).limit(20)
    )).scalars().all()
    return FlowListOut(flows=[
        FlowOut(
            id=str(f.id), trigger=f.trigger, state=f.state,
            messages_sent=f.messages_sent, paused=f.paused_by_user,
            created_at=f.created_at.isoformat() if f.created_at else "",
            finished_at=f.finished_at.isoformat() if f.finished_at else None,
        ) for f in rows
    ])


@router.post("/flows/{flow_id}/pause")
async def pause_flow(
    flow_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Pause a proactive flow."""
    f = (await db.execute(
        select(ProactiveFlow).where(ProactiveFlow.id == flow_id, ProactiveFlow.user_id == user.id)
    )).scalar_one_or_none()
    if f is None:
        raise HTTPException(status_code=404, detail="flow not found")
    f.paused_by_user = True
    f.state = "cancelled"
    f.finished_at = datetime.now(timezone.utc)
    await db.commit()
    return {"ok": True, "flow_id": str(f.id), "state": f.state}


@router.get("/goals", response_model=GoalListOut)
async def list_goals(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """List the user's active goals."""
    rows = (await db.execute(
        select(Goal).where(Goal.user_id == user.id, Goal.state == "active")
        .order_by(Goal.created_at.desc()).limit(20)
    )).scalars().all()
    return GoalListOut(goals=[
        GoalOut(
            id=str(g.id), title=g.title, description=g.description,
            why_matters=g.why_matters, state=g.state,
            created_at=g.created_at.isoformat() if g.created_at else "",
        ) for g in rows
    ])


@router.post("/goals", response_model=GoalOut)
async def add_goal(
    body: GoalIn,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Add a new life goal."""
    g = Goal(
        user_id=user.id, title=body.title, description=body.description,
        why_matters=body.why_matters, state="active",
    )
    db.add(g)
    await db.commit()
    await db.refresh(g)
    return GoalOut(
        id=str(g.id), title=g.title, description=g.description,
        why_matters=g.why_matters, state=g.state,
        created_at=g.created_at.isoformat() if g.created_at else "",
    )


@router.get("/proposals", response_model=ProposalListOut)
async def list_proposals(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """List pending skill proposals."""
    rows = (await db.execute(
        select(SkillProposal).where(
            SkillProposal.user_id == user.id,
            SkillProposal.state == "pending",
        ).order_by(SkillProposal.created_at.desc()).limit(20)
    )).scalars().all()
    return ProposalListOut(proposals=[
        ProposalOut(
            id=str(p.id), rationale=p.rationale, evidence_count=p.evidence_count,
            target_skill_id=p.target_skill_id, diff_text=p.diff_text,
            state=p.state, created_at=p.created_at.isoformat() if p.created_at else "",
        ) for p in rows
    ])


@router.post("/proposals/{proposal_id}/accept")
async def accept_proposal(
    proposal_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Accept a pending proposal.

    For v4.2.0 this is a stub: it marks the proposal as accepted
    in the DB. The actual skill-creation / skill-update happens
    in v5.x (when we have the per-user LearnedSkill machinery).
    """
    p = (await db.execute(
        select(SkillProposal).where(
            SkillProposal.id == proposal_id, SkillProposal.user_id == user.id,
        )
    )).scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="proposal not found")
    if p.state != "pending":
        raise HTTPException(status_code=400, detail=f"proposal already {p.state}")
    p.state = "accepted"
    p.resolved_at = datetime.now(timezone.utc)
    await db.commit()
    return {"ok": True, "proposal_id": str(p.id), "state": p.state}


@router.post("/proposals/{proposal_id}/reject")
async def reject_proposal(
    proposal_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Reject a pending proposal."""
    p = (await db.execute(
        select(SkillProposal).where(
            SkillProposal.id == proposal_id, SkillProposal.user_id == user.id,
        )
    )).scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="proposal not found")
    if p.state != "pending":
        raise HTTPException(status_code=400, detail=f"proposal already {p.state}")
    p.state = "rejected"
    p.resolved_at = datetime.now(timezone.utc)
    await db.commit()
    return {"ok": True, "proposal_id": str(p.id), "state": p.state}
