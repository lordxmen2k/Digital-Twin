"""Format-specific export endpoints (v3.1.0).

The existing /api/me/export endpoint continues to emit JSON. The
new endpoints here add human-readable formats:
- GET /api/exports/markdown  -> zip of .md files
- GET /api/exports/html      -> single self-contained HTML
- GET /api/exports/pdf       -> paginated PDF

All three share the same data-loading logic and the same
ETHICS.md disclosure header. They differ only in the renderer.
"""
from __future__ import annotations

import io
import zipfile
from datetime import datetime, timezone

import structlog
from fastapi import APIRouter, Depends
from fastapi.responses import Response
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
from app.services.exporter import (
    ExportData,
    assemble_export_data,
    render_html,
    render_markdown,
    render_pdf,
)

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/exports", tags=["exports"])

APP_VERSION = "3.1.0"


async def _load_export_data(user: User, db: AsyncSession) -> ExportData:
    """Load all the data needed for any export format. Centralized
    so format-specific endpoints don't duplicate queries."""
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

    return assemble_export_data(
        user_dict={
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
        twin_dict={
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
        conversations=conv_data,
        memories=[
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
        voice_profiles=[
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
        refresh_tokens=[
            {
                "id": str(rt.id),
                "created_at": rt.created_at.isoformat() if rt.created_at else None,
                "expires_at": rt.expires_at.isoformat() if rt.expires_at else None,
                "revoked_at": rt.revoked_at.isoformat() if rt.revoked_at else None,
                "user_agent": rt.user_agent,
            }
            for rt in refresh_tokens
        ],
    )


def _ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


@router.get("/markdown")
async def export_markdown(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Download a zip of Markdown files (importable into Obsidian, Bear, Notion)."""
    data = await _load_export_data(user, db)
    body = render_markdown(data, app_version=APP_VERSION)
    return Response(
        content=body,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="twin-export-{_ts()}.zip"',
        },
    )


@router.get("/html")
async def export_html(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Download a self-contained HTML archive (opens in any browser)."""
    data = await _load_export_data(user, db)
    body = render_html(data, app_version=APP_VERSION)
    return Response(
        content=body,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="twin-export-{_ts()}.html"',
        },
    )


@router.get("/pdf")
async def export_pdf(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Download a paginated PDF of your data.

    Requires the `fpdf2` Python package. If it's not installed,
    the response is a minimal plain-text PDF (the data is still
    in there). Install fpdf2 for the formatted version.
    """
    data = await _load_export_data(user, db)
    body = render_pdf(data, app_version=APP_VERSION)
    return Response(
        content=body,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="twin-export-{_ts()}.pdf"',
        },
    )
