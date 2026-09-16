"""HTTP API endpoints for the Video feature (v2.2.0).

Mirrors the bot's /video command. Used by the frontend settings page
and the dashboard gallery.

Endpoints:
- POST /api/video/generate         — build a new video (on-demand)
- GET  /api/video/list             — list the user's videos (gallery)
- GET  /api/video/{id}             — get one video's metadata
- GET  /api/video/{id}/file        — stream the MP4 bytes
- PATCH /api/video/settings        — daily story on/off + time
- GET  /api/video/settings         — current daily story settings
"""
from __future__ import annotations

import io
import logging
import structlog
from datetime import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import Twin, TwinVideo, User
from app.db.session import get_db
from app.services.video import (
    DEFAULT_STILLS,
    NARRATION_TARGET_CHARS,
    VideoBuildError,
    VideoService,
    get_video_service,
    is_ffmpeg_available,
)

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/video", tags=["video"])


# ---------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------
class VideoGenerateRequest(BaseModel):
    scene: str = Field(..., min_length=3, max_length=500)
    n_stills: int = Field(default=DEFAULT_STILLS, ge=3, le=7)
    with_music: bool = False
    # Optional: pre-supplied narration text. If absent, the LLM
    # generates one from the scene. If supplied, the API uses it
    # verbatim (caller is responsible for tone).
    narration: str | None = Field(default=None, max_length=600)


class VideoStillOut(BaseModel):
    id: str
    file_path: str  # server-side path; only used internally
    image_base64: str | None = None  # populated on the parent video response
    prompt: str


class VideoOut(BaseModel):
    id: str
    trigger: str
    narration_text: str
    duration_s: float
    aspect_ratio: str
    status: str  # "generating" | "ready" | "failed"
    error: str | None = None
    file_size_bytes: int
    created_at: str  # ISO
    sent_at: str | None = None  # ISO, if delivered to Telegram
    # stills NOT included by default — use /api/video/{id} for details
    still_count: int = 0


class VideoDetailOut(VideoOut):
    stills: list[VideoStillOut] = []


class VideoSettingsRequest(BaseModel):
    daily_enabled: bool
    daily_time: str = Field(..., description="HH:MM 24h local time")


class VideoSettingsOut(BaseModel):
    daily_enabled: bool
    daily_time: str
    daily_timezone: str  # user's IANA timezone, or 'UTC' if unset


# ---------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------
@router.get("/settings", response_model=VideoSettingsOut)
async def get_settings(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> VideoSettingsOut:
    twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()
    # Default to 08:00 daily, disabled
    return VideoSettingsOut(
        daily_enabled=twin.video_daily_enabled or False,
        daily_time=twin.video_daily_time or "08:00",
        daily_timezone=twin.video_daily_timezone or "UTC",
    )


@router.patch("/settings", response_model=VideoSettingsOut)
async def update_settings(
    req: VideoSettingsRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> VideoSettingsOut:
    # Validate the time string
    try:
        h, m = req.daily_time.split(":")
        h_i, m_i = int(h), int(m)
        if not (0 <= h_i < 24 and 0 <= m_i < 60):
            raise ValueError
    except (ValueError, AttributeError):
        raise HTTPException(400, "daily_time must be HH:MM 24h format")

    twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()
    twin.video_daily_enabled = req.daily_enabled
    twin.video_daily_time = req.daily_time
    await db.commit()
    return VideoSettingsOut(
        daily_enabled=twin.video_daily_enabled,
        daily_time=twin.video_daily_time,
        daily_timezone=twin.video_daily_timezone or "UTC",
    )


@router.post("/generate", response_model=VideoDetailOut)
async def generate_video(
    req: VideoGenerateRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> VideoDetailOut:
    """Build a new video. Returns 503 if ffmpeg is not installed."""
    if not is_ffmpeg_available():
        raise HTTPException(
            503,
            "ffmpeg is not installed on this machine. Install it "
            "(https://ffmpeg.org) and restart the backend."
        )

    from app.services.video import VideoBuildRequest
    from app.services.llm import get_ollama_client
    from app.services.voice_out import TTSService
    from app.services.look import get_look_service

    video = get_video_service(
        tts=TTSService(),
        look=get_look_service(),
        llm=get_ollama_client(),
    )

    # 1) Generate or use the supplied narration
    if req.narration:
        narration_text = req.narration
    else:
        # Seed with the user's recent conversation topics for a
        # more 'in the moment' feel.
        from app.db.models import Conversation, Turn
        recent_topics: list[str] = []
        try:
            stmt = (
                select(Turn.twin_text)
                .where(Turn.user_id == user.id)
                .order_by(Turn.created_at.desc())
                .limit(6)
            )
            rows = (await db.execute(stmt)).scalars().all()
            recent_topics = [t for t in rows if t][:3]
        except Exception:
            pass
        narration_text = await video.generate_narration(
            user=user,
            scene=req.scene,
            recent_topics=recent_topics,
            trigger="on_demand",
        )

    # 2) Generate per-still scene descriptions (the LLM splits the
    # narration into N visual moments, or we use a simple split if
    # the LLM is unavailable).
    still_descriptions = _split_narration_into_scenes(narration_text, req.n_stills)
    if not still_descriptions:
        still_descriptions = [req.scene] * req.n_stills

    # 3) Build
    build_req = VideoBuildRequest(
        user=user,
        trigger="on_demand",
        narration_text=narration_text,
        still_descriptions=still_descriptions,
        n_stills=req.n_stills,
        with_music=req.with_music,
    )
    try:
        result = await video.build_video(db, build_req)
    except VideoBuildError as e:
        raise HTTPException(500, str(e))

    return _to_detail_out(result.twin_video, result.stills)


@router.get("/list", response_model=list[VideoOut])
async def list_videos(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
    limit: int = 30,
) -> list[VideoOut]:
    """List the user's videos, newest first. Used by the dashboard gallery."""
    stmt = (
        select(TwinVideo)
        .where(TwinVideo.user_id == user.id)
        .order_by(TwinVideo.created_at.desc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [_to_out(v) for v in rows]


@router.get("/{video_id}", response_model=VideoDetailOut)
async def get_video(
    video_id: str,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> VideoDetailOut:
    stmt = select(TwinVideo).where(
        TwinVideo.id == video_id, TwinVideo.user_id == user.id
    )
    v = (await db.execute(stmt)).scalar_one_or_none()
    if not v:
        raise HTTPException(404, "Video not found")
    # Hydrate the stills
    still_ids = v.still_image_ids or []
    stills: list[VideoStillOut] = []
    if still_ids:
        from app.db.models import GeneratedImage
        from sqlalchemy import cast
        import uuid as _uuid
        # The IDs are strings; convert to UUIDs for the query
        uuids = []
        for sid in still_ids:
            try:
                uuids.append(_uuid.UUID(sid))
            except (ValueError, AttributeError):
                continue
        if uuids:
            rows = (
                await db.execute(
                    select(GeneratedImage).where(GeneratedImage.id.in_(uuids))
                )
            ).scalars().all()
            # Preserve the order from still_image_ids
            by_id = {str(s.id): s for s in rows}
            for sid in still_ids:
                if sid in by_id:
                    s = by_id[sid]
                    stills.append(VideoStillOut(
                        id=str(s.id),
                        file_path=s.file_path,
                        prompt=s.prompt,
                    ))
    return _to_detail_out(v, stills)


@router.get("/{video_id}/file")
async def get_video_file(
    video_id: str,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Stream the MP4 bytes. Used by the dashboard player + the bot
    to send the file via Telegram."""
    stmt = select(TwinVideo).where(
        TwinVideo.id == video_id, TwinVideo.user_id == user.id
    )
    v = (await db.execute(stmt)).scalar_one_or_none()
    if not v:
        raise HTTPException(404, "Video not found")
    if v.status != "ready" or not v.video_path:
        raise HTTPException(400, f"Video not ready (status: {v.status})")
    path = Path(v.video_path)
    if not path.exists():
        raise HTTPException(404, "Video file missing on disk")
    return StreamingResponse(
        io.BytesIO(path.read_bytes()),
        media_type="video/mp4",
        headers={"Content-Disposition": f'attachment; filename="twin-video-{v.id}.mp4"'},
    )


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def _to_out(v: TwinVideo) -> VideoOut:
    return VideoOut(
        id=str(v.id),
        trigger=v.trigger,
        narration_text=v.narration_text,
        duration_s=v.duration_s,
        aspect_ratio=v.aspect_ratio,
        status=v.status,
        error=v.error,
        file_size_bytes=v.file_size_bytes,
        created_at=v.created_at.isoformat() if v.created_at else "",
        sent_at=v.sent_at.isoformat() if v.sent_at else None,
        still_count=len(v.still_image_ids or []),
    )


def _to_detail_out(v: TwinVideo, stills) -> VideoDetailOut:
    base = _to_out(v)
    return VideoDetailOut(
        **base.model_dump(),
        stills=[VideoStillOut(
            id=s.id,
            file_path=s.file_path,
            prompt=s.prompt,
        ) for s in stills],
    )


def _split_narration_into_scenes(narration: str, n_scenes: int) -> list[str]:
    """Cheap scene splitter: split narration into N roughly-equal
    chunks by sentence. Used when the LLM is unavailable or as a
    fallback."""
    import re
    sentences = re.split(r"(?<=[.!?])\s+", narration.strip())
    sentences = [s.strip() for s in sentences if s.strip()]
    if not sentences:
        return []
    if len(sentences) <= n_scenes:
        # Pad with the last sentence
        while len(sentences) < n_scenes:
            sentences.append(sentences[-1])
        return sentences
    # Otherwise, group sentences into n_scenes chunks
    chunk_size = len(sentences) / n_scenes
    chunks = []
    for i in range(n_scenes):
        start = int(i * chunk_size)
        end = int((i + 1) * chunk_size) if i < n_scenes - 1 else len(sentences)
        chunks.append(" ".join(sentences[start:end]))
    return chunks
