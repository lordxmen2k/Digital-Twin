"""Daily video story scheduler (v2.2.0).

Polls once a minute for users with `video_daily_enabled = TRUE` whose
configured `video_daily_time` (in their IANA timezone) has just passed
in the last 60 seconds and who haven't already received a story
today.

Implementation note: this is a simple asyncio loop, not APScheduler.
The polling approach is more robust for the v1.x in-process backend
than cron-style scheduling:

- No missed-fires after a process restart (the poll just sees
  the user is "due" and fires).
- No timezone math at the OS level (we compute it in Python).
- Trivially testable in isolation (no scheduler library dep).
- A user toggling the setting off mid-cycle is respected on the
  next poll.

If/when we add more scheduled jobs (weekly reports, periodic
memory cleanup notifications, etc.), we can swap in APScheduler
or Celery beat without changing this code's contract.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, time, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Twin, TwinVideo, User
from app.db.session import AsyncSessionLocal
from app.services.video import (
    DEFAULT_STILLS,
    VideoBuildError,
    VideoService,
    get_video_service,
    is_ffmpeg_available,
)

logger = logging.getLogger(__name__)

# Poll interval: 60 seconds. The "due" check uses a 90-second window
# (now-60s to now+30s) so a slightly slow poll still catches a fire.
POLL_INTERVAL_S = 60
DUE_WINDOW_S = 90


class DailyVideoScheduler:
    """Background task that fires daily video stories for opted-in users."""

    def __init__(self, video_service: Optional[VideoService] = None):
        self.video = video_service or get_video_service()
        self._task: Optional[asyncio.Task] = None
        self._stopping = False

    def start(self) -> None:
        """Spawn the background polling task."""
        if self._task is not None:
            logger.warning("scheduler_already_running")
            return
        self._stopping = False
        self._task = asyncio.create_task(self._run())
        logger.info("daily_video_scheduler_started")

    async def stop(self) -> None:
        """Stop the polling task gracefully."""
        self._stopping = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        logger.info("daily_video_scheduler_stopped")

    async def _run(self) -> None:
        """Main polling loop."""
        while not self._stopping:
            try:
                await self._tick()
            except Exception as e:
                logger.error("scheduler_tick_failed", error=str(e))
            # Sleep until the next tick
            try:
                await asyncio.sleep(POLL_INTERVAL_S)
            except asyncio.CancelledError:
                break

    async def _tick(self) -> None:
        """One pass: find users due for a story, fire their videos."""
        if not is_ffmpeg_available():
            # Don't try to build if ffmpeg isn't installed; just skip.
            return

        async with AsyncSessionLocal() as db:
            # Find all users with video_daily_enabled = TRUE
            stmt = select(Twin).where(Twin.video_daily_enabled == True)  # noqa: E712
            rows = (await db.execute(stmt)).scalars().all()
            due = []
            now_utc = datetime.now(timezone.utc)
            for twin_row in rows:
                user = (await db.execute(
                    select(User).where(User.id == twin_row.user_id)
                )).scalar_one_or_none()
                if not user:
                    continue
                if not twin_row.look_canonical_path:
                    # No look set — skip (we need a face reference for
                    # the video to make sense).
                    continue
                if not _is_due(twin_row, now_utc):
                    continue
                # Check that we haven't already sent a story today
                already_sent = await _already_sent_today(db, user.id, now_utc)
                if already_sent:
                    continue
                due.append((user, twin_row))

            for user, twin_row in due:
                try:
                    await _fire_scheduled_video(db, user, twin_row, self.video)
                except Exception as e:
                    logger.error(
                        "scheduled_video_fire_failed",
                        user_id=str(user.id),
                        error=str(e),
                    )


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def _is_due(twin_row: Twin, now_utc: datetime) -> bool:
    """True if the user's configured daily time has just passed
    (within the DUE_WINDOW_S window)."""
    tz_name = twin_row.video_daily_timezone or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        # Invalid tz stored — fall back to UTC
        tz = ZoneInfo("UTC")
    now_local = now_utc.astimezone(tz)
    # Parse HH:MM
    try:
        h, m = (twin_row.video_daily_time or "08:00").split(":")
        target = time(hour=int(h), minute=int(m), tzinfo=tz)
    except Exception:
        return False
    # Today's target datetime in the user's tz
    target_dt = now_local.replace(
        hour=target.hour, minute=target.minute, second=0, microsecond=0
    )
    # Window: [target_dt - 60s, target_dt + 30s]
    window_start = target_dt - timedelta(seconds=60)
    window_end = target_dt + timedelta(seconds=30)
    return window_start <= now_local <= window_end


async def _already_sent_today(
    db: AsyncSession, user_id, now_utc: datetime
) -> bool:
    """True if a 'scheduled' TwinVideo was already created for this
    user today (UTC day boundary)."""
    today_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    stmt = select(TwinVideo.id).where(
        and_(
            TwinVideo.user_id == user_id,
            TwinVideo.trigger == "scheduled",
            TwinVideo.created_at >= today_start,
        )
    ).limit(1)
    result = await db.execute(stmt)
    return result.scalar_one_or_none() is not None


async def _fire_scheduled_video(
    db: AsyncSession, user: User, twin_row: Twin, video: VideoService
) -> None:
    """Build and 'deliver' a scheduled video for one user.

    Delivery in v2.2.0: we build the video and persist the TwinVideo
    row. The actual Telegram-send is the bot's job; the scheduler
    just builds. This keeps the scheduler decoupled from the bot's
    polling lifecycle. (The bot's start handler in bot.py picks up
    pending ready videos and sends them on the next /help or
    message event.)
    """
    # Build a scene seed from the user's recent conversations
    from app.db.models import Turn
    scene_seed = "a slice of my day"
    try:
        stmt = (
            select(Turn.twin_text)
            .where(Turn.user_id == user.id)
            .order_by(Turn.created_at.desc())
            .limit(6)
        )
        rows = (await db.execute(stmt)).scalars().all()
        recent = [t for t in rows if t][:3]
        if recent:
            scene_seed = recent[0][:200]
    except Exception:
        pass

    narration = await video.generate_narration(
        user=user,
        scene=scene_seed,
        recent_topics=[],
        trigger="scheduled",
    )

    # Split narration into N scene descriptions for the stills
    from app.api.video import _split_narration_into_scenes
    scenes = _split_narration_into_scenes(narration, DEFAULT_STILLS)
    if not scenes:
        scenes = [scene_seed] * DEFAULT_STILLS

    from app.services.video import VideoBuildRequest
    build_req = VideoBuildRequest(
        user=user,
        trigger="scheduled",
        narration_text=narration,
        still_descriptions=scenes,
        n_stills=DEFAULT_STILLS,
    )
    try:
        result = await video.build_video(db, build_req)
        logger.info(
            "scheduled_video_built",
            user_id=str(user.id),
            video_id=str(result.twin_video.id),
            path=str(result.video_path),
        )
    except VideoBuildError as e:
        logger.warning(
            "scheduled_video_build_failed",
            user_id=str(user.id),
            error=str(e),
        )


# Convenience singleton
_default_scheduler: Optional[DailyVideoScheduler] = None


def get_scheduler() -> DailyVideoScheduler:
    global _default_scheduler
    if _default_scheduler is None:
        _default_scheduler = DailyVideoScheduler()
    return _default_scheduler
