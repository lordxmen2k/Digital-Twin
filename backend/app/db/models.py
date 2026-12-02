"""Database models for the digital twin."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class Base(DeclarativeBase):
    """SQLAlchemy declarative base."""

    pass


class User(Base):
    """End user of the system (the person whose twin it is)."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    name: Mapped[str | None] = mapped_column(String(100))
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, index=True)
    telegram_username: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Onboarding state
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, default=False)
    onboarding_step: Mapped[str | None] = mapped_column(String(50))  # Current wizard step
    questionnaire_answers: Mapped[dict | None] = mapped_column(JSONB)  # Raw answers

    # Subscription
    tier: Mapped[str] = mapped_column(String(20), default="free")  # free | pro | plus
    messages_this_month: Mapped[int] = mapped_column(Integer, default=0)
    messages_reset_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Relationships
    twin: Mapped["Twin"] = relationship(back_populates="user", uselist=False, cascade="all, delete")
    conversations: Mapped[list["Conversation"]] = relationship(
        back_populates="user", cascade="all, delete"
    )
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        back_populates="user", cascade="all, delete"
    )


class Twin(Base):
    """The digital twin configuration for a user."""

    __tablename__ = "twins"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )

    # Identity
    name: Mapped[str] = mapped_column(String(100))  # What the twin calls itself
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    # Voice configuration
    default_voice_id: Mapped[str] = mapped_column(String(100))
    # Nullable in the DB because the column was added in a later migration
    # (20260916_0001_add_default_voice_name) after the table was already
    # populated by earlier onboarding attempts. New twins always set this.
    default_voice_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    current_voice_id: Mapped[str] = mapped_column(String(100))  # Active voice
    current_voice_name: Mapped[str] = mapped_column(String(100))
    # Per-provider voice preferences. Voice IDs are provider-specific
    # (e.g., local Kokoro uses 'am_puck', MiniMax uses 'English_Upbeat_Woman'),
    # so each provider needs its own saved ID. Set by the voice picker UI
    # or by the TTS facade on first synthesis. Added in migration 20260918_0001,
    # renamed from piper_* to local_* in 20261202_0001 when Kokoro replaced
    # Piper as the local engine.
    local_voice_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    local_voice_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    minimax_voice_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    minimax_voice_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    voice_profiles: Mapped[list[dict]] = mapped_column(
        JSONB, default=list
    )  # Saved voice profiles: [{"name": "Work", "voice_id": "...", "voice_name": "..."}]

    # Persona
    persona_prompt: Mapped[str] = mapped_column(Text, default="")
    persona_summary: Mapped[str] = mapped_column(Text, default="")
    persona_traits: Mapped[dict] = mapped_column(JSONB, default=dict)
    learning_signals: Mapped[list[dict]] = mapped_column(
        JSONB, default=list
    )  # Cumulative learning from conversations

    # v4.2.0 body schema (8 nullable columns, fully opt-in).
    # The migration 20260915_0002_body_schema_and_tasks.py creates
    # these columns. Each is None by default; the butler asks
    # before persisting. No auto-detection from photos.
    body_gender: Mapped[str | None] = mapped_column(String(20), nullable=True)
    body_height_cm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    body_weight_kg: Mapped[int | None] = mapped_column(Integer, nullable=True)
    body_top_size: Mapped[str | None] = mapped_column(String(20), nullable=True)
    body_bottom_size: Mapped[str | None] = mapped_column(String(20), nullable=True)
    body_shoe_size: Mapped[str | None] = mapped_column(String(20), nullable=True)
    body_fit_pref: Mapped[str | None] = mapped_column(String(20), nullable=True)
    body_favorite_pieces: Mapped[list[str]] = mapped_column(JSONB, default=list)

    # v4.4.0 entertainment + rideshare (3 new columns).
    # movie-recommendation skill reads streaming_services + genre_preferences.
    # mature_content is the explicit opt-in for NC-17 / adult content.
    # rideshare_preference is referenced by the out_with_friends scenario.
    streaming_services: Mapped[list[str]] = mapped_column(JSONB, default=list)
    genre_preferences: Mapped[list[str]] = mapped_column(JSONB, default=list)
    mature_content: Mapped[bool] = mapped_column(Boolean, default=False)
    rideshare_preference: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # v4.5.0 focus schedule (for deep_work_guard scenario).
    # e.g. {"mon": ["09:00-12:00"], "wed": ["14:00-17:00"]}
    focus_block_schedule: Mapped[dict] = mapped_column(JSONB, default=dict)

    # Stats
    total_messages: Mapped[int] = mapped_column(Integer, default=0)
    total_conversations: Mapped[int] = mapped_column(Integer, default=0)
    avg_user_rating: Mapped[float | None] = mapped_column(Float)  # 1-5 stars

    # Memory summary
    memory_count: Mapped[int] = mapped_column(Integer, default=0)

    # v2.1.0: Visual identity (look). The user picks a face/look that
    # becomes the canonical reference for all future image generations.
    # Generated, not uploaded (per ETHICS.md refusal 2.8). Null = the
    # user has not picked a look yet; image gen proceeds without a
    # reference (backward-compatible behavior from v1.2).
    look_canonical_path: Mapped[str | None] = mapped_column(String(500))
    # The prompt that generated the canonical image
    look_style_prompt: Mapped[str | None] = mapped_column(Text)
    # MiniMax generation seed for reproducibility
    look_generation_seed: Mapped[int | None] = mapped_column(BigInteger)
    # When the user picked this look
    look_chosen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Prior looks, kept for a 30-day rollback window. List of file paths;
    # the sidecar JSON at each path has the full prompt/seed/archived_at.
    look_archived_paths: Mapped[list[str]] = mapped_column(JSONB, default=list)

    # v2.2.0: Daily video story (opt-in, default off per ETHICS.md 2.10).
    # The APScheduler in main.py polls these columns to decide when
    # to build a video for the user.
    video_daily_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    video_daily_time: Mapped[str] = mapped_column(String(5), default="08:00")
    video_daily_timezone: Mapped[str] = mapped_column(String(50), default="UTC")

    # v3.2.0: Per-conversation persona mode (opt-in, default 'default').
    # 4 modes: 'default' | 'focused' | 'playful' | 'sincere'. These
    # are system-prompt modifiers, not new personalities. The twin's
    # identity, voice, and memories are unchanged — only the
    # surface tone shifts. See SPEC_V3_PRIVATE_SUITE.md section 2.
    # There is intentionally NO 'romantic', 'professional', or
    # 'roleplay' mode — these are out of scope per ETHICS.md
    # (refusal 2.4: romantic framing; refusal 2.3: manufactured
    # vulnerability).
    persona_mode: Mapped[str] = mapped_column(String(20), default="default")
    # When the user last changed the mode. Audit trail.
    persona_mode_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # v3.3.0: Voice-memo journal (opt-in, default off per ETHICS.md 2.10).
    # A private journal where the user can record thoughts that are NOT
    # conversations with the twin. The journal is visible only to the
    # user, never included in LLM context, and never exported unless
    # explicitly requested. The video hook (journal_in_video) is a
    # separate, narrower opt-in: the next-morning video can pull the
    # most recent journal entry as a "what's on my mind" hook.
    journal_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    journal_in_video: Mapped[bool] = mapped_column(Boolean, default=False)

    # v3.5.0: MCP per-user tool enable/disable. The MCP server exposes
    # 6 tools (send_message, search_memories, get_persona, generate_image,
    # list_conversations, export). The user can disable any of them;
    # the disabled list is stored here.
    mcp_disabled_tools: Mapped[list[str]] = mapped_column(JSONB, default=list)

    # v3.7.0: Voice style mirroring (opt-in, default off per ETHICS.md 2.10).
    # The twin can mirror 5 aspects of the user's style (catches,
    # sentence length, punctuation, emoji usage, formality) but NOT
    # 4 others (pronunciation, voice, distinctive humor, profanity
    # amplification). The profile is updated weekly from the last
    # 50 turns.
    style_mirror_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # The last computed style profile (JSONB blob). NULL = no profile
    # computed yet. Updated weekly by the scheduler.
    last_style_profile: Mapped[dict | None] = mapped_column(JSONB)

    # Relationships
    user: Mapped["User"] = relationship(back_populates="twin")


class Conversation(Base):
    """A chat session between user and twin."""

    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    message_count: Mapped[int] = mapped_column(Integer, default=0)
    user_rating: Mapped[int | None] = mapped_column(Integer)  # 1-5 from user
    topic_summary: Mapped[str | None] = mapped_column(Text)
    transcript: Mapped[list[dict]] = mapped_column(JSONB, default=list)  # Full turn log

    # Relationships
    user: Mapped["User"] = relationship(back_populates="conversations")
    turns: Mapped[list["Turn"]] = relationship(
        back_populates="conversation", cascade="all, delete", order_by="Turn.created_at"
    )


class Turn(Base):
    """A single user→twin exchange (user message + twin reply)."""

    __tablename__ = "turns"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    # User input
    user_text: Mapped[str] = mapped_column(Text)  # Transcribed user audio
    user_audio_duration_s: Mapped[float | None] = mapped_column(Float)
    user_audio_was_voice: Mapped[bool] = mapped_column(Boolean, default=True)

    # Twin output
    twin_text: Mapped[str] = mapped_column(Text)  # What the twin said (text)
    twin_audio_duration_s: Mapped[float | None] = mapped_column(Float)
    twin_voice_id: Mapped[str] = mapped_column(String(100))

    # Feedback
    user_rating: Mapped[int | None] = mapped_column(Integer)  # 1-5
    user_feedback: Mapped[str | None] = mapped_column(Text)  # "that wasn't me"

    # Memory
    memories_used: Mapped[list[str]] = mapped_column(JSONB, default=list)  # Memory IDs referenced
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024))  # For semantic search

    # Relationships
    conversation: Mapped["Conversation"] = relationship(back_populates="turns")


class Memory(Base):
    """A piece of information the twin has learned about the user."""

    __tablename__ = "memories"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    last_accessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    access_count: Mapped[int] = mapped_column(Integer, default=0)

    # Content
    content: Mapped[str] = mapped_column(Text)  # "User's dog is named Max"
    category: Mapped[str] = mapped_column(String(50), index=True)
    # Categories: fact, preference, story, person, opinion, decision, event

    # Source
    source_type: Mapped[str] = mapped_column(String(20))  # questionnaire | conversation
    source_turn_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    confidence: Mapped[float] = mapped_column(Float, default=0.8)  # 0-1

    # Embedding for semantic search
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024))

    # User control
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False)  # User marked as important
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    # v1.2: When the memory was archived (pruned or forgotten). NULL = still active.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # v1.2: Why was it archived? NULL = active; otherwise "user_forgot" | "auto_prune" | "consolidated"
    archived_reason: Mapped[str | None] = mapped_column(String(50))

    # v1.2: Episodic vs semantic memory
    # semantic: timeless fact (e.g. "User has a dog named Max") — full weight forever
    # episodic: dated event (e.g. "On 2026-09-06 user went to the beach") — weight decays over time
    is_episodic: Mapped[bool] = mapped_column(Boolean, default=False)
    # When the event happened (NULL = unknown). For semantic memories, leave NULL.
    event_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # How fast the memory decays. 0.0 = no decay (semantic), 1.0 = lose half its weight in 30 days
    decay_rate: Mapped[float] = mapped_column(Float, default=0.0)

    # v3.4.0: Multi-modal attachment. Optional image attached to the
    # memory. Hard rules:
    # - The IMAGE is never sent to the LLM as raw bytes. Only the
    #   text `content` (and `attachment_description`) reach the
    #   orchestrator.
    # - The image is shown to the user only when the memory is
    #   recalled by the UI (via the GET endpoint serving bytes).
    # - Total per-user storage is capped at 100MB (see
    #   `MEMORY_ATTACHMENT_USER_CAP_BYTES` in the API layer).
    # - Attachments are excluded from JSON exports by default.
    attachment_path: Mapped[str | None] = mapped_column(String(500))
    attachment_mime: Mapped[str | None] = mapped_column(String(50))
    # Human-readable description of the image. This IS what the
    # LLM gets. Set when the attachment is created (via the VLM).
    attachment_description: Mapped[str | None] = mapped_column(Text)
    # The raw bytes — never used by the LLM orchestrator
    attachment_size_bytes: Mapped[int | None] = mapped_column(Integer)

    # ── Bi-temporal validity (Mnemosyne port) ───────────────────────────
    # A fact is INVALIDATED, never deleted. When a new observation
    # supersedes an older one, the older row keeps its place in history
    # but its validity window is closed, so recall stops returning it.
    #
    #   valid_from    — when this fact became true in the WORLD
    #   valid_to      — when it stopped being true (NULL = still current)
    #   superseded_by — the fact that replaced this one
    #
    # Without this, a user who says "my oven is 220" and later "my oven
    # is 230" ends up with two live facts, and the retriever surfaces
    # whichever one happens to win the cosine tie.
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, index=True
    )
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("memories.id", ondelete="SET NULL")
    )


class VoiceProfile(Base):
    """A saved voice configuration the user can switch between."""

    __tablename__ = "voice_profiles"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(50))  # "Default", "Work", "Late night"
    voice_id: Mapped[str] = mapped_column(String(100))
    voice_name: Mapped[str] = mapped_column(String(100))
    speed: Mapped[float] = mapped_column(Float, default=1.0)
    pitch: Mapped[int] = mapped_column(Integer, default=0)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class JournalEntry(Base):
    """A private journal entry (v3.3.0). The user's private space for
    thoughts that are NOT conversations with the twin.

    Hard rules:
    - Never included in LLM context automatically.
    - Never exported unless the user explicitly exports the journal.
    - The video hook (twin.journal_in_video) is a SEPARATE opt-in;
      even when the user enables it, only the most recent entry's
      TEXT is used (never audio, never full transcript).
    - If the entry contains grief / mental-health content, the
      narration is *about* the entry (e.g. "you've been reflective
      this week"), not a re-narration of it.
    """

    __tablename__ = "journal_entries"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )

    # The entry content
    text: Mapped[str] = mapped_column(Text, default="")
    # If the user sent a voice memo, the audio path on disk.
    # Optional — text-only entries are valid.
    audio_path: Mapped[str | None] = mapped_column(String(500))
    audio_duration_s: Mapped[float | None] = mapped_column(Float)

    # Mood: 'great' | 'okay' | 'meh' | 'low' | 'rough' (5 levels).
    # Optional. The user can set it via /journal_mood.
    mood: Mapped[str | None] = mapped_column(String(20))

    # Tags: list of freeform strings. The user can add via /journal_tag.
    # Used for filtering in /journal_browse.
    tags: Mapped[list[str]] = mapped_column(JSONB, default=list)

    # Set if the user explicitly marked "use in tomorrow's video".
    # Single-use flag — the video scheduler clears it after using it.
    use_in_next_video: Mapped[bool] = mapped_column(Boolean, default=False)

    # Audit
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False)


class RefreshToken(Base):
    """Long-lived refresh token for staying logged in. Revoked on logout."""

    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # We store a hash of the token, not the token itself, so a DB dump doesn't
    # give an attacker the ability to forge sessions.
    token_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Audit fields
    user_agent: Mapped[str | None] = mapped_column(String(500))
    ip_address: Mapped[str | None] = mapped_column(String(45))  # IPv6 max length

    # Relationships
    user: Mapped["User"] = relationship(back_populates="refresh_tokens")


class GeneratedImage(Base):
    """An image generated by the twin via MiniMax image-01.

    We persist these so the user can:
    - Browse the gallery in settings ("Hey, what did you send me last week?")
    - Re-send to themselves
    - Use as a reference for future image-to-image generations

    The actual PNG bytes live on disk (storage_dir). The DB row holds the
    metadata. This keeps the DB small while letting us serve images fast.
    """

    __tablename__ = "generated_images"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # What the LLM asked MiniMax to draw (the actual prompt sent to image-01)
    prompt: Mapped[str] = mapped_column(Text)
    # The user's original request, before the LLM rewrote it into a detailed prompt
    user_request: Mapped[str | None] = mapped_column(Text)
    # How the image was generated
    aspect_ratio: Mapped[str] = mapped_column(String(10), default="1:1")
    size: Mapped[str] = mapped_column(String(20), default="1024x1024")
    # Where the file lives on disk (relative to the storage dir)
    file_path: Mapped[str] = mapped_column(String(500))
    # MiniMax returned URL (kept for 30 days for re-download, then discarded)
    source_url: Mapped[str | None] = mapped_column(String(1000))
    # Optional: was this an I2I generation? If so, the reference image
    reference_image_path: Mapped[str | None] = mapped_column(String(500))
    # If this image was sent via Telegram, the message ID we sent it under
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)
    # Timing
    generation_duration_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    # v2.2.0: if this still is part of an assembled video, the
    # twin_videos.id it belongs to. NULL = standalone image.
    parent_video_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    # Relationships
    user: Mapped["User"] = relationship()


class TwinVideo(Base):
    """A short video clip assembled from generated stills + narration.

    Each row represents one finished or in-progress video. The actual
    MP4 lives on disk in `data/twin_videos/<user_id>/<video_id>.mp4`;
    the DB row holds the metadata and the cross-references to the
    still images that compose it.

    Triggered by either:
    - 'scheduled': the daily-story APScheduler job, fires at the
      user's chosen time (default 08:00 local).
    - 'on_demand': the user ran /video or POST /api/video/generate.

    Status flow:
    'generating' -> 'ready' on success, 'generating' -> 'failed' on
    unrecoverable error. The user's gallery filters out 'generating'
    and shows 'failed' rows with the error message inline.
    """

    __tablename__ = "twin_videos"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # What triggered this video
    trigger: Mapped[str] = mapped_column(String(20))  # "scheduled" | "on_demand"
    # The narration script (LLM-generated, then TTS'd)
    narration_text: Mapped[str] = mapped_column(Text)
    narration_audio_path: Mapped[str] = mapped_column(String(500))
    # The final MP4 path (set when status='ready')
    video_path: Mapped[str | None] = mapped_column(String(500))
    duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    aspect_ratio: Mapped[str] = mapped_column(String(10), default="9:16")
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    # GeneratedImage IDs in scene order. The order matters: still
    # #0 plays first, still #1 second, etc.
    still_image_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # Telegram delivery tracking (set after send_video succeeds)
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    # 'generating' | 'ready' | 'failed'
    status: Mapped[str] = mapped_column(String(20), default="generating")
    error: Mapped[str | None] = mapped_column(Text)

    # Relationships
    user: Mapped["User"] = relationship()


class TwinLookAsset(Base):
    """An image that was ever a candidate for the user's twin's look.

    Every face image the user generated in the 4-candidate grid picker
    is stored here, regardless of whether they chose it. This table is
    the source of truth for:
    - 30-day rollback (when the user regenerates, the old canonical is
      marked archived_at = NOW(); a cleanup job deletes archived rows
      older than 30 days)
    - 5-per-day regeneration cap (count today's rows by user_id)
    - Future analytics on what looks get picked
    """

    __tablename__ = "twin_look_assets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    is_canonical: Mapped[bool] = mapped_column(Boolean, default=False)
    file_path: Mapped[str] = mapped_column(String(500))
    style_prompt: Mapped[str] = mapped_column(Text)
    generation_seed: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    # When the canonical status was revoked (regenerate, reset to default).
    # NULL = still in the rollback window. After 30 days, the cleanup job
    # deletes the row AND the file on disk.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # True iff the user clicked "Pick this one" in the 4-candidate grid.
    # Used to compute the pick rate (analytics-only, never leaves the
    # user's local machine).
    chosen_from_grid: Mapped[bool] = mapped_column(Boolean, default=False)

    # Relationships
    user: Mapped["User"] = relationship()


class Ping(Base):
    """A proactive ping sent to the user (v3.8.0).

    Hard constraints (enforced in code + tested):
    1. At most 1 ping per calendar week per user.
    2. The user must have explicitly enabled pings (opt-in).
    3. No escalation: a 👍 ping doesn't lead to more pings.
    4. No streaks: the UI never shows "X weeks in a row!".
    5. Same LLM orchestrator path: pings are generated via the
       normal chat flow, not a special "ping" prompt.
    6. Text-only: pings are text messages, never voice/image.
    7. "Good reason" gate: a check function decides if the ping
       is worth sending.
    """

    __tablename__ = "pings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    text: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(String(100))
    iso_week: Mapped[str] = mapped_column(String(10), index=True)
    feedback: Mapped[int | None] = mapped_column(Integer)  # +1=good, -1=bad, NULL=no response
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    user_replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped["User"] = relationship()


class PingsSchedule(Base):
    """Per-user schedule for proactive pings (v3.8.0)."""

    __tablename__ = "pings_schedule"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True, unique=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    preferred_day_of_week: Mapped[int] = mapped_column(Integer, default=0)  # 0=Mon..6=Sun
    preferred_hour: Mapped[int] = mapped_column(Integer, default=10)  # 0..23
    timezone: Mapped[str] = mapped_column(String(50), default="UTC")
    # 0.0 = never ping even with a good reason; 1.0 = always ping
    # when the gate approves. The feedback loop adjusts this by
    # ±10% per month, capped at [0.0, 1.0].
    adaptation_level: Mapped[float] = mapped_column(Float, default=0.5)
    last_feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


# ============================================================================
# v4.1.0 — Skills Foundation
# ============================================================================

class Skill(Base):
    """A registered skill, loaded from disk at startup (v4.1.0).

    A skill is a directory under `backend/app/skills/<id>/` containing
    a SKILL.md (YAML frontmatter + Markdown body). At startup, the
    skill_loader reads every SKILL.md, validates it, and inserts a
    row here. The dispatcher reads this table to know what skills
    are available.

    Skills are GLOBAL (not per-user). Per-user enable/disable is on
    UserSkillPreference.

    Schema is purely additive. No existing table is modified.
    """

    __tablename__ = "skills"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    # e.g. "fridge-recipe", "stock-research", "event-outfit"
    version: Mapped[str] = mapped_column(String(20))
    # e.g. "0.1.0"
    name: Mapped[str] = mapped_column(String(200))
    # Human display name, e.g. "Fridge Recipe"
    description: Mapped[str] = mapped_column(Text)
    # The short description used by the dispatcher for semantic matching.
    # 20-500 chars, validated at load time.
    category: Mapped[str] = mapped_column(String(50))
    # e.g. "cooking", "finance", "lifestyle"
    sensitive_domain: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Closed set: None | "money" | "legal" | "medical" | "investment"
    requires_user_context: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # e.g. ["body_schema", "persona"] - what user data the skill needs
    cost_estimate: Mapped[dict] = mapped_column(JSONB, default=dict)
    # {"min_usd": 0.01, "typical_usd": 0.04, "max_usd": 0.15}
    skill_md_path: Mapped[str] = mapped_column(String(500))
    # Absolute path to the SKILL.md on disk
    skill_body: Mapped[str] = mapped_column(Text)
    # The full Markdown body (after YAML frontmatter). Cached here so
    # the runner doesn't re-read the file on every invocation.
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Master toggle. Per-user toggle is on UserSkillPreference.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class UserSkillPreference(Base):
    """Per-user enable/disable for a skill (v4.1.0).

    Default behavior: a new user has all skills ENABLED unless they
    opt out via /settings/skills. The refusal library (e.g. sensitive
    domains) applies regardless of this preference.

    Empty in v4.1.0 by default. Rows are created on first toggle.
    """

    __tablename__ = "user_skill_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    skill_id: Mapped[str] = mapped_column(
        String(100), ForeignKey("skills.id", ondelete="CASCADE"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    user: Mapped["User"] = relationship()


class SkillInvocation(Base):
    """Audit log of every skill invocation (v4.1.0).

    Powers /settings/skills history and the refusal audit log at
    /settings/refusals. One row per skill run, regardless of outcome.

    Cost and duration are captured for the per-user budget display.
    The `result_json` column holds the structured SkillResult so the
    user can revisit what the skill produced.
    """

    __tablename__ = "skill_invocations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=_uuid
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    skill_id: Mapped[str] = mapped_column(
        String(100), ForeignKey("skills.id", ondelete="CASCADE"), index=True
    )
    skill_version: Mapped[str] = mapped_column(String(20))
    turn_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True
    )
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    refused: Mapped[bool] = mapped_column(Boolean, default=False)
    refusal_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # "pass" | "fail" | "skipped" | None
    emotional_congruence: Mapped[str | None] = mapped_column(String(20), nullable=True)
    result_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, index=True
    )

    user: Mapped["User"] = relationship()


# ============================================================================
# v4.2.0 — Tasks, ProactiveFlow, Goals, SkillFeedback, SkillProposal, body_schema
# ============================================================================

# ----- body_schema fields appended to the Twin model (additive migration) -----
# These 8 fields are added in the v4.2.0 migration. We define them here
# so SQLAlchemy is aware of them; the migration creates the actual
# columns on the existing twins table.
#
# The pattern: SQLAlchemy declarative_base with Mapped[] on the same class.
# We modify the existing Twin class to include these new fields.

# ----- Task, ProactiveFlow, Goal, SkillFeedback, SkillProposal, SkillGapSignal -----

class Task(Base):
    """A long-running background unit of work (v4.2.0).

    State machine: pending -> running -> awaiting_user -> done | failed | cancelled | expired.
    """
    __tablename__ = "tasks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    skill_id: Mapped[str] = mapped_column(
        String(100), ForeignKey("skills.id", ondelete="CASCADE"), index=True
    )
    state: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # The user message that started this task
    input_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    # The partial / final result so far
    output_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    # If state=awaiting_user, the questions the skill needs answered
    clarifying_questions: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # The user's response to the clarifying questions (when answered)
    user_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Audit
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Heartbeat for stuck-task detection (the worker updates this on each tick)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # If this task was spawned as a subtask of another
    parent_task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )

    user: Mapped["User"] = relationship()


class ProactiveFlow(Base):
    """A multi-message proactive flow (v4.2.0).

    State machine: pending -> asked -> responded -> done | expired | cancelled
                  (with optional 'asked_again' intermediate)
    """
    __tablename__ = "proactive_flows"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # The reason: one of the 5 good reasons (never a forbidden reason)
    trigger: Mapped[str] = mapped_column(String(50))
    # The structured payload (e.g. event details, task id, etc.)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    # The messages exchanged (as a list of {role, text, sent_at})
    messages: Mapped[list[dict]] = mapped_column(JSONB, default=list)
    state: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # 'pending' | 'asked' | 'asked_again' | 'responded' | 'skill_triggered' | 'done' | 'expired' | 'cancelled'
    messages_sent: Mapped[int] = mapped_column(Integer, default=0)
    # The 3 good reasons a flow can be paused per-type by the user
    paused_by_user: Mapped[bool] = mapped_column(Boolean, default=False)
    last_user_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship()


class Goal(Base):
    """A user-stated life direction (v4.2.0)."""
    __tablename__ = "goals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    why_matters: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(20), default="active")
    # 'active' | 'completed' | 'paused' | 'abandoned'
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    user: Mapped["User"] = relationship()


class SkillFeedback(Base):
    """Explicit user feedback on a skill's output (v4.2.0)."""
    __tablename__ = "skill_feedback"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    skill_id: Mapped[str] = mapped_column(
        String(100), ForeignKey("skills.id", ondelete="CASCADE"), index=True
    )
    skill_invocation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("skill_invocations.id", ondelete="SET NULL"),
        nullable=True,
    )
    feedback_type: Mapped[str] = mapped_column(String(20))
    # 'positive' | 'negative' | 'clarification' | 'abandon'
    feedback_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The user turn the feedback was on
    turn_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class SkillProposal(Base):
    """A proposed new skill OR proposed update to an existing skill (v4.2.0)."""
    __tablename__ = "skill_proposals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # The full proposed SKILL.md content (for new skills) or the
    # proposed patch (for updates to existing skills).
    proposed_skill_md: Mapped[str] = mapped_column(Text)
    rationale: Mapped[str] = mapped_column(Text)
    # How many gap signals triggered this proposal
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    # Sample messages that triggered the signals
    evidence_sample: Mapped[list[str]] = mapped_column(JSONB, default=list)
    state: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # 'pending' | 'accepted' | 'rejected' | 'postponed' | 'expired'
    # For proposals to UPDATE an existing skill
    target_skill_id: Mapped[str | None] = mapped_column(
        String(100), ForeignKey("skills.id", ondelete="SET NULL"), nullable=True
    )
    # Diff against the current skill body, for display
    diff_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When the user postpones, this is set; the proposal is resurfaced later
    postpone_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SkillGapSignal(Base):
    """A signal that the user is asking for something no skill handles (v4.2.0)."""
    __tablename__ = "skill_gap_signals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # The topic (a short slug derived from the user's request, e.g. "logo-design")
    topic: Mapped[str] = mapped_column(String(200), index=True)
    # The user's original message that triggered this signal
    sample_message: Mapped[str] = mapped_column(Text)
    # Optional: the LLM's reasoning about why this could be a skill
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class UserPreferences(Base):
    """Per-user preferences (v4.2.0). Single row per user.

    Stores the user's tone mode (congruent | neutral) and the
    'use my goals as context' toggle. The tone mode gates the
    emotional-congruence check (per v4.1.0).
    """
    __tablename__ = "user_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # emotional-congruence: 'congruent' (default) or 'neutral' (flat tone)
    twin_tone_mode: Mapped[str] = mapped_column(String(20), default="congruent")
    # Whether ProactiveFlow can reference the user's Goals
    use_goals_as_context: Mapped[bool] = mapped_column(Boolean, default=True)
    # Whether the SkillEvaluator's proposal flow is enabled
    skill_proposals_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Per-type opt-in for ProactiveFlow reasons (e.g. user can disable event reminders)
    # JSON: {"user_mentioned_event": true, "user_asked_unanswered": true, ...}
    proactive_flow_opt_ins: Mapped[dict] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
