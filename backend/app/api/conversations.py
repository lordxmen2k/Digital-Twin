"""Conversations API: list, get, delete — requires auth."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import Conversation, Memory, Turn, User
from app.db.session import get_db

logger = structlog.get_logger(__name__)
router = APIRouter()


# ----- Schemas -----

class TurnResponse(BaseModel):
    id: str
    user_text: str
    twin_text: str
    user_audio_duration_s: float | None
    twin_voice_id: str
    user_rating: int | None
    user_feedback: str | None
    created_at: str


class ConversationSummary(BaseModel):
    id: str
    started_at: str
    ended_at: str | None
    message_count: int
    topic_summary: str | None
    user_rating: int | None


class ConversationListResponse(BaseModel):
    total: int
    conversations: list[ConversationSummary]


class ConversationDetailResponse(BaseModel):
    id: str
    started_at: str
    ended_at: str | None
    message_count: int
    topic_summary: str | None
    user_rating: int | None
    turns: list[TurnResponse]


# ----- Endpoints -----

@router.get("", response_model=ConversationListResponse)
async def list_conversations(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    count_stmt = select(func.count(Conversation.id)).where(Conversation.user_id == user.id)
    total = (await db.execute(count_stmt)).scalar() or 0

    stmt = (
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.started_at.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(stmt)
    convs = list(result.scalars().all())
    return ConversationListResponse(
        total=total,
        conversations=[
            ConversationSummary(
                id=str(c.id),
                started_at=c.started_at.isoformat(),
                ended_at=c.ended_at.isoformat() if c.ended_at else None,
                message_count=c.message_count,
                topic_summary=c.topic_summary,
                user_rating=c.user_rating,
            )
            for c in convs
        ],
    )


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    conv = await db.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise HTTPException(404, "Conversation not found")

    stmt = (
        select(Turn)
        .where(Turn.conversation_id == conversation_id)
        .order_by(Turn.created_at)
    )
    result = await db.execute(stmt)
    turns = list(result.scalars().all())
    return ConversationDetailResponse(
        id=str(conv.id),
        started_at=conv.started_at.isoformat(),
        ended_at=conv.ended_at.isoformat() if conv.ended_at else None,
        message_count=conv.message_count,
        topic_summary=conv.topic_summary,
        user_rating=conv.user_rating,
        turns=[
            TurnResponse(
                id=str(t.id),
                user_text=t.user_text,
                twin_text=t.twin_text,
                user_audio_duration_s=t.user_audio_duration_s,
                twin_voice_id=t.twin_voice_id,
                user_rating=t.user_rating,
                user_feedback=t.user_feedback,
                created_at=t.created_at.isoformat(),
            )
            for t in turns
        ],
    )


@router.delete("/{conversation_id}")
async def delete_conversation(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Delete a conversation and its memories (CASCADE via FK)."""
    conv = await db.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise HTTPException(404, "Conversation not found")

    # Also soft-delete memories that came from this conversation
    turn_ids_subq = select(Turn.id).where(Turn.conversation_id == conversation_id).subquery()
    mem_stmt = select(Memory).where(
        Memory.source_turn_id.in_(turn_ids_subq),
        Memory.is_pinned == False,  # noqa: E712
    )
    mem_result = await db.execute(mem_stmt)
    for mem in mem_result.scalars().all():
        mem.is_deleted = True

    await db.delete(conv)
    await db.commit()
    logger.info("conversation_deleted", user_id=str(user.id), conversation_id=str(conversation_id))
    return {"ok": True}
