"""Telegram bot handlers for the Video feature (v2.2.0).

Mirrors the /api/video endpoints. Supports:

- /video <scene description> — build a video, send the MP4
- /videos — list the user's recent videos (with thumbnails)
- /video_settings — show current daily-story setting, link to web UI

Delivery: the bot calls VideoService.build_video() directly, then
sends the resulting MP4 via Telegram's sendVideo. If the user has
no look set, we tell them to set one first (per the v2.2.0
look-required dependency).
"""
from __future__ import annotations

import io
import logging

import structlog
from telegram import Update
from telegram.ext import ContextTypes
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Twin, TwinVideo, User
from app.db.session import AsyncSessionLocal
from app.services.llm import OllamaClient
from app.services.look import get_look_service
from app.services.video import (
    DEFAULT_STILLS,
    VideoBuildError,
    VideoService,
    get_video_service,
    is_ffmpeg_available,
)
from app.services.voice_out import TTSService

logger = structlog.get_logger(__name__)


async def cmd_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The /video command. Usage: /video <scene description>"""
    user_tg = update.effective_user
    args = context.args or []
    scene = " ".join(args).strip() if args else ""

    if not scene:
        await update.effective_chat.send_message(
            "🎬 *Video generation*\n\n"
            "Usage: `/video <scene>`\n\n"
            "Examples:\n"
            "• `/video at the beach`\n"
            "• `/video a cozy morning at the coffee shop`\n"
            "• `/video my morning routine`\n\n"
            "_You need a look set first (`/look`)._",
            parse_mode="Markdown",
        )
        return

    if not is_ffmpeg_available():
        await update.effective_chat.send_message(
            "⚠️ Video generation needs ffmpeg installed on the server. "
            "Install it (https://ffmpeg.org) and restart."
        )
        return

    # Verify the user has a look
    async with AsyncSessionLocal() as db:
        user = await _get_user(db, user_tg.id)
        if not user or not user.onboarding_completed:
            await update.effective_chat.send_message(
                "Please complete onboarding first."
            )
            return
        twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()
        if not twin.look_canonical_path:
            await update.effective_chat.send_message(
                "🎨 Set a look first with `/look`, then come back. "
                "Videos need a face to use as the reference."
            )
            return

    # Build the video
    await update.effective_chat.send_message(
        f"🎬 Building a video about: _{scene}_ ...\n"
        f"This usually takes 30-60 seconds. Hang tight."
    )

    video = get_video_service(
        tts=TTSService(),
        look=get_look_service(),
        # No LLM here — we use the LLM in the orchestrator's existing
        # process. For narration, the API endpoint injects context.
        # The bot version uses a simple narration from the scene.
    )

    async with AsyncSessionLocal() as db:
        user = await _get_user(db, user_tg.id)
        narration_text = await video.generate_narration(
            user=user,
            scene=scene,
            recent_topics=[],
            trigger="on_demand",
        )
        # Split narration into scenes
        from app.api.video import _split_narration_into_scenes
        still_descs = _split_narration_into_scenes(narration_text, DEFAULT_STILLS)
        if not still_descs:
            still_descs = [scene] * DEFAULT_STILLS

        from app.services.video import VideoBuildRequest
        build_req = VideoBuildRequest(
            user=user,
            trigger="on_demand",
            narration_text=narration_text,
            still_descriptions=still_descs,
            n_stills=DEFAULT_STILLS,
        )
        try:
            result = await video.build_video(db, build_req)
        except VideoBuildError as e:
            await update.effective_chat.send_message(f"⚠️ Video build failed: {e}")
            return

    # Send the MP4
    try:
        with open(result.video_path, "rb") as f:
            video_bytes = f.read()
        await update.effective_chat.send_video(
            video=io.BytesIO(video_bytes),
            caption=(
                f"🎬 _{scene}_\n\n"
                f"_{result.twin_video.duration_s:.0f}s · "
                f"{result.twin_video.aspect_ratio} · "
                f"AI-generated · your twin_\n"
                f"_Synthesized image — not a real person._"
            ),
            supports_streaming=True,
        )
    except Exception as e:
        logger.error("video_send_failed", error=str(e))
        await update.effective_chat.send_message(
            "I built the video but couldn't send it. Try again?"
        )


async def cmd_videos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """List the user's recent videos (last 5)."""
    user_tg = update.effective_user
    async with AsyncSessionLocal() as db:
        user = await _get_user(db, user_tg.id)
        if not user:
            return
        stmt = (
            select(TwinVideo)
            .where(TwinVideo.user_id == user.id)
            .order_by(TwinVideo.created_at.desc())
            .limit(5)
        )
        rows = (await db.execute(stmt)).scalars().all()

    if not rows:
        await update.effective_chat.send_message(
            "📭 No videos yet. Try `/video <scene>` to make one."
        )
        return

    lines = [f"🎬 *Your last {len(rows)} videos:*\n"]
    for v in rows:
        icon = {"ready": "✅", "generating": "⏳", "failed": "❌"}.get(v.status, "?")
        when = v.created_at.strftime("%Y-%m-%d %H:%M") if v.created_at else "?"
        lines.append(
            f"{icon} `{v.id[:8]}` — {v.trigger} · "
            f"{v.duration_s:.0f}s · {when}\n"
            f"   _{v.narration_text[:60]}{'...' if len(v.narration_text) > 60 else ''}_"
        )
    await update.effective_chat.send_message(
        "\n".join(lines), parse_mode="Markdown"
    )


async def cmd_video_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show the daily-video settings (read-only in Telegram; link to web for changes)."""
    user_tg = update.effective_user
    async with AsyncSessionLocal() as db:
        user = await _get_user(db, user_tg.id)
        if not user:
            return
        twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()

    status = "✅ on" if twin.video_daily_enabled else "⏸ off"
    await update.effective_chat.send_message(
        f"🎬 *Daily video story:* {status}\n"
        f"⏰ *Time:* {twin.video_daily_time or '08:00'} "
        f"({twin.video_daily_timezone or 'UTC'})\n\n"
        f"_Change this in the web settings page:_\n"
        f"{getattr(context.bot, '_settings_url', 'http://localhost:3000')}/settings/look",
        parse_mode="Markdown",
    )


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
async def _get_user(db: AsyncSession, telegram_id: int) -> User | None:
    stmt = select(User).where(User.telegram_id == telegram_id)
    return (await db.execute(stmt)).scalar_one_or_none()
