"""video — v2.2.0 AI-influencer slideshow clips

Revision ID: 20260908_0002
Revises: 20260908_0001
Create Date: 2026-09-08 16:00:00.000000

Adds the v2.2.0 video feature: short MP4 clips assembled from
look-consistent stills + voiceover narration + ambient music.

New table `twin_videos`:
- One row per video, regardless of trigger (scheduled daily story
  vs on-demand /video command).
- narration_text + narration_audio_path: the script + TTS output.
- video_path: the final MP4 on disk.
- still_image_ids: JSONB list of GeneratedImage IDs that compose
  the video, in scene order. (Cross-ref to generated_images; the
  parent_video_id column on generated_images is the inverse.)
- telegram_message_id: set when the video is sent via Telegram.
- status: 'generating' | 'ready' | 'failed'.

New column on `generated_images`:
- parent_video_id (UUID, nullable): the twin_videos.id this still
  belongs to. Null for stills not part of any video (regular
  /image generations).

Backfill: not applicable. Existing users (v2.1.0) upgrade with
no data loss; the video feature is opt-in (off by default in
settings). New users in v2.2+ see the daily-video toggle during
onboarding; default is off until the user enables it.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "20260908_0002"
down_revision: Union[str, None] = "20260908_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ---- Add parent_video_id to generated_images ---------------------
    op.execute("""
        ALTER TABLE generated_images
        ADD COLUMN IF NOT EXISTS parent_video_id UUID
    """)
    # Partial index for "find stills that belong to a video" — used by
    # the cleanup job and the gallery view.
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_generated_images_parent_video
        ON generated_images (parent_video_id)
        WHERE parent_video_id IS NOT NULL
    """)

    # ---- Add daily-video settings columns to twins ------------------
    # video_daily_enabled: opt-in, default off (per ETHICS.md 2.10)
    # video_daily_time: HH:MM 24h local, default '08:00'
    # video_daily_timezone: IANA timezone name, default 'UTC' until
    #   the user sets one. The scheduler uses this to compute
    #   when to fire.
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS video_daily_enabled BOOLEAN NOT NULL DEFAULT FALSE
    """)
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS video_daily_time VARCHAR(5) NOT NULL DEFAULT '08:00'
    """)
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS video_daily_timezone VARCHAR(50) NOT NULL DEFAULT 'UTC'
    """)
    # Partial index for the scheduler scan
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_twins_daily_video_enabled
        ON twins (user_id)
        WHERE video_daily_enabled = TRUE
    """)

    # ---- Create twin_videos ------------------------------------------
    op.execute("""
        CREATE TABLE IF NOT EXISTS twin_videos (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL
                REFERENCES users(id) ON DELETE CASCADE,
            trigger VARCHAR(20) NOT NULL,
            narration_text TEXT NOT NULL,
            narration_audio_path VARCHAR(500) NOT NULL,
            video_path VARCHAR(500),
            duration_s FLOAT NOT NULL DEFAULT 0.0,
            aspect_ratio VARCHAR(10) NOT NULL DEFAULT '9:16',
            file_size_bytes INTEGER NOT NULL DEFAULT 0,
            still_image_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            telegram_message_id BIGINT,
            sent_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            status VARCHAR(20) NOT NULL DEFAULT 'generating',
            error TEXT
        )
    """)
    # Index for "list a user's videos, newest first" (settings gallery)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_twin_videos_user_created
        ON twin_videos (user_id, created_at DESC)
    """)
    # Index for the scheduler: "find all users with daily_video_enabled
    # whose last video is older than 24h" — partial index narrows the
    # scan to the set of users with videos enabled.
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_twin_videos_status
        ON twin_videos (status, created_at DESC)
        WHERE status IN ('ready', 'failed')
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_twins_daily_video_enabled")
    op.execute("DROP INDEX IF EXISTS ix_twin_videos_status")
    op.execute("DROP INDEX IF EXISTS ix_twin_videos_user_created")
    op.execute("DROP TABLE IF EXISTS twin_videos")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS video_daily_timezone")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS video_daily_time")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS video_daily_enabled")
    op.execute("DROP INDEX IF EXISTS ix_generated_images_parent_video")
    op.execute("ALTER TABLE generated_images DROP COLUMN IF EXISTS parent_video_id")
