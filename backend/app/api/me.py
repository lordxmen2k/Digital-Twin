"""User account self-service: data export, account deletion."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import (
    Conversation,
    Memory,
    RefreshToken,
    Turn,
    Twin,
    User,
    VoiceProfile,
)
from app.db.session import get_db

logger = structlog.get_logger(__name__)
router = APIRouter()


@router.get("/export")
async def export_my_data(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Download a JSON snapshot of all data we have on you.

    Includes: account info, twin, all conversations + turns, all memories,
    voice profiles, refresh token metadata (no tokens themselves).
    Audio is not included — we don't keep it after transcription.
    """
    # Load everything in parallel-ish (sequential but each is one query)
    twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one_or_none()
    conversations = list((await db.execute(
        select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.started_at)
    )).scalars().all())
    memory_list = list((await db.execute(
        select(Memory).where(Memory.user_id == user.id, Memory.is_deleted == False)  # noqa: E712
    )).scalars().all())
    voice_profiles = list((await db.execute(
        select(VoiceProfile).where(VoiceProfile.user_id == user.id)
    )).scalars().all())
    refresh_tokens = list((await db.execute(
        select(RefreshToken).where(RefreshToken.user_id == user.id)
    )).scalars().all())

    # Load turns for each conversation
    conv_data = []
    for conv in conversations:
        turns = list((await db.execute(
            select(Turn).where(Turn.conversation_id == conv.id).order_by(Turn.created_at)
        )).scalars().all())
        conv_data.append({
            "id": str(conv.id),
            "started_at": conv.started_at.isoformat() if conv.started_at else None,
            "ended_at": conv.ended_at.isoformat() if conv.ended_at else None,
            "message_count": conv.message_count,
            "topic_summary": conv.topic_summary,
            "user_rating": conv.user_rating,
            "turns": [
                {
                    "id": str(t.id),
                    "user_text": t.user_text,
                    "twin_text": t.twin_text,
                    "twin_voice_id": t.twin_voice_id,
                    "user_rating": t.user_rating,
                    "user_feedback": t.user_feedback,
                    "created_at": t.created_at.isoformat() if t.created_at else None,
                }
                for t in turns
            ],
        })

    data = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "schema_version": "1.0",
        "user": {
            "id": str(user.id),
            "email": user.email,
            "name": user.name,
            "telegram_id": user.telegram_id,
            "telegram_username": user.telegram_username,
            "created_at": user.created_at.isoformat() if user.created_at else None,
            "last_active_at": user.last_active_at.isoformat() if user.last_active_at else None,
            "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
            "tier": user.tier,
            "messages_this_month": user.messages_this_month,
            "questionnaire_answers": user.questionnaire_answers,
        },
        "twin": {
            "id": str(twin.id),
            "name": twin.name,
            "persona_summary": twin.persona_summary,
            "persona_traits": twin.persona_traits,
            "default_voice_id": twin.default_voice_id,
            "current_voice_id": twin.current_voice_id,
            "current_voice_name": twin.current_voice_name,
            "total_messages": twin.total_messages,
            "memory_count": twin.memory_count,
            "created_at": twin.created_at.isoformat() if twin.created_at else None,
        } if twin else None,
        "conversations": conv_data,
        "memories": [
            {
                "id": str(m.id),
                "content": m.content,
                "category": m.category,
                "confidence": m.confidence,
                "source_type": m.source_type,
                "is_pinned": m.is_pinned,
                "access_count": m.access_count,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in memory_list
        ],
        "voice_profiles": [
            {
                "id": str(v.id),
                "name": v.name,
                "voice_id": v.voice_id,
                "voice_name": v.voice_name,
                "speed": v.speed,
                "pitch": v.pitch,
                "is_default": v.is_default,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in voice_profiles
        ],
        "refresh_tokens_metadata": [
            {
                "id": str(rt.id),
                "created_at": rt.created_at.isoformat() if rt.created_at else None,
                "expires_at": rt.expires_at.isoformat() if rt.expires_at else None,
                "revoked_at": rt.revoked_at.isoformat() if rt.revoked_at else None,
                "user_agent": rt.user_agent,
            }
            for rt in refresh_tokens
        ],
    }

    body = json.dumps(data, indent=2, default=str)
    filename = f"digital-twin-export-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.json"
    return Response(
        content=body,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


@router.delete("")
async def delete_my_account(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Permanently delete your account and all associated data.

    This is a hard delete. CASCADE removes the twin, conversations, turns,
    memories, voice profiles, and refresh tokens. There is no undo.
    """
    user_id = str(user.id)
    logger.warning("account_deletion_requested", user_id=user_id, email=user.email)

    # Delete the user. CASCADE in the FKs handles related rows.
    await db.delete(user)
    await db.commit()

    logger.warning("account_deleted", user_id=user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
