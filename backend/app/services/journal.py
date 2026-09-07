"""Journal service (v3.3.0). Private voice-memo journal.

Hard rules (enforced here AND tested in test_journal.py):
1. The journal is OFF by default (per ETHICS.md 2.10).
2. Journal text is NEVER mixed into the LLM context automatically.
3. The video hook (journal_in_video) only consumes TEXT, never audio.
4. When the video narration uses a journal entry, it produces
   narration ABOUT the entry, not a re-narration of it.
5. is_archived entries are excluded from all queries by default.
6. The /export/markdown endpoint does NOT include the journal
   unless the user explicitly opts in (TODO: v3.3.1).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import JournalEntry, Twin, User


# Mood levels. Single source of truth.
VALID_MOODS: frozenset[str] = frozenset({"great", "okay", "meh", "low", "rough"})


@dataclass
class JournalEntrySummary:
    """A trimmed-down view of an entry for API responses."""
    id: str
    text: str
    has_audio: bool
    audio_duration_s: float | None
    mood: str | None
    tags: list[str]
    use_in_next_video: bool
    created_at: str
    is_archived: bool


def _to_summary(entry: JournalEntry) -> JournalEntrySummary:
    return JournalEntrySummary(
        id=str(entry.id),
        text=entry.text or "",
        has_audio=bool(entry.audio_path),
        audio_duration_s=entry.audio_duration_s,
        mood=entry.mood,
        tags=list(entry.tags or []),
        use_in_next_video=entry.use_in_next_video,
        created_at=entry.created_at.isoformat() if entry.created_at else "",
        is_archived=entry.is_archived,
    )


def is_valid_mood(mood: str | None) -> bool:
    """True if the mood is one of the 5 allowed levels."""
    if mood is None:
        return False
    return mood in VALID_MOODS


def normalize_mood(mood: str | None) -> str | None:
    """Coerce a possibly-bad value to a valid mood. None passes through."""
    if mood is None:
        return None
    if is_valid_mood(mood):
        return mood
    return None


def is_journal_enabled(user: User) -> bool:
    """The user has explicitly enabled the journal. Always check this
    before doing anything with the journal — it's the gate."""
    if not user or not user.twin:
        return False
    return bool(user.twin.journal_enabled)


async def create_entry(
    db: AsyncSession,
    user: User,
    text: str = "",
    audio_path: str | None = None,
    audio_duration_s: float | None = None,
    mood: str | None = None,
    tags: list[str] | None = None,
) -> JournalEntry:
    """Create a new journal entry. Refuses silently if the journal
    is not enabled — returns None in that case so the caller can
    show a friendly 'enable the journal first' message."""
    if not is_journal_enabled(user):
        return None  # type: ignore[return-value]
    entry = JournalEntry(
        user_id=user.id,
        text=text or "",
        audio_path=audio_path,
        audio_duration_s=audio_duration_s,
        mood=normalize_mood(mood),
        tags=list(tags or []),
        use_in_next_video=False,
        is_archived=False,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry


async def list_entries(
    db: AsyncSession,
    user: User,
    limit: int = 30,
    include_archived: bool = False,
    tag: str | None = None,
    mood: str | None = None,
) -> list[JournalEntry]:
    """List the user's journal entries, newest first."""
    stmt = select(JournalEntry).where(JournalEntry.user_id == user.id)
    if not include_archived:
        stmt = stmt.where(JournalEntry.is_archived == False)  # noqa: E712
    stmt = stmt.order_by(JournalEntry.created_at.desc()).limit(limit)
    entries = list((await db.execute(stmt)).scalars().all())
    if tag:
        entries = [e for e in entries if tag in (e.tags or [])]
    if mood:
        entries = [e for e in entries if e.mood == mood]
    return entries


async def get_entry(db: AsyncSession, user: User, entry_id: uuid.UUID) -> JournalEntry | None:
    """Fetch a single entry by ID. Returns None if not found OR if
    it belongs to a different user (do NOT leak existence)."""
    stmt = select(JournalEntry).where(
        JournalEntry.id == entry_id,
        JournalEntry.user_id == user.id,
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def update_entry(
    db: AsyncSession,
    user: User,
    entry_id: uuid.UUID,
    text: str | None = None,
    mood: str | None = None,
    tags: list[str] | None = None,
) -> JournalEntry | None:
    """Update an entry's text, mood, and/or tags. Audio can't be
    replaced once set (it's just a record of what was said)."""
    entry = await get_entry(db, user, entry_id)
    if not entry:
        return None
    if text is not None:
        entry.text = text
    if mood is not None:
        entry.mood = normalize_mood(mood)
    if tags is not None:
        entry.tags = list(tags)
    await db.commit()
    await db.refresh(entry)
    return entry


async def archive_entry(
    db: AsyncSession, user: User, entry_id: uuid.UUID
) -> bool:
    """Soft-delete: marks is_archived=True. Returns True if the
    entry existed and was archived, False otherwise."""
    entry = await get_entry(db, user, entry_id)
    if not entry:
        return False
    entry.is_archived = True
    await db.commit()
    return True


async def mark_for_video(
    db: AsyncSession, user: User, entry_id: uuid.UUID
) -> bool:
    """Mark an entry as the next-morning video hook. Returns True
    if the entry existed. Single-use — the video scheduler will
    clear this flag when it consumes the entry."""
    entry = await get_entry(db, user, entry_id)
    if not entry:
        return False
    # Clear the flag on any other entry first
    other_entries = list((await db.execute(
        select(JournalEntry).where(
            JournalEntry.user_id == user.id,
            JournalEntry.use_in_next_video == True,  # noqa: E712
            JournalEntry.id != entry_id,
        )
    )).scalars().all())
    for e in other_entries:
        e.use_in_next_video = False
    entry.use_in_next_video = True
    await db.commit()
    return True


async def consume_video_hook(
    db: AsyncSession, user: User
) -> JournalEntry | None:
    """Called by the video scheduler. Returns the entry that was
    marked for the video, and clears the flag. Returns None if
    no entry is marked."""
    stmt = select(JournalEntry).where(
        JournalEntry.user_id == user.id,
        JournalEntry.use_in_next_video == True,  # noqa: E712
        JournalEntry.is_archived == False,  # noqa: E712
    ).order_by(JournalEntry.created_at.desc()).limit(1)
    entry = (await db.execute(stmt)).scalar_one_or_none()
    if not entry:
        return None
    entry.use_in_next_video = False
    await db.commit()
    return entry


async def get_mood_summary(
    db: AsyncSession, user: User, days: int = 7
) -> dict[str, int]:
    """Count of entries per mood in the last N days. Used for the
    journal dashboard widget."""
    from datetime import datetime, timedelta, timezone
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    stmt = select(JournalEntry).where(
        JournalEntry.user_id == user.id,
        JournalEntry.is_archived == False,  # noqa: E712
        JournalEntry.created_at >= cutoff,
    )
    entries = list((await db.execute(stmt)).scalars().all())
    counts: dict[str, int] = {m: 0 for m in VALID_MOODS}
    for e in entries:
        if e.mood and e.mood in counts:
            counts[e.mood] += 1
    return counts


def summarize_for_video(entry: JournalEntry) -> str:
    """Convert a journal entry to a SHORT narration prompt the
    video scheduler can use. NEVER returns the full text — that
    would amount to a re-narration. Instead it returns a 1-line
    description of the entry's mood, length, and a tiny sample
    of the opening phrase.

    Sensitive-content guard: if the entry's mood is 'low' or
    'rough' (which the spec associates with grief, anxiety,
    depression, etc.), the opening is replaced with a generic
    "a reflective note" so the actual words never reach the
    video narration — not even the first 10. This is a
    hard guard against accidentally broadcasting grief or
    mental-health content.

    The full text is intentionally NOT included. The video
    scheduler is responsible for the actual narration, and it
    should use the LLM to compose something about the entry.
    """
    text = (entry.text or "").strip()
    if not text:
        return f"A voice memo from {entry.created_at:%B %-d}."
    # Length bucket
    word_count = len(text.split())
    if word_count < 20:
        length = "a quick note"
    elif word_count < 100:
        length = "a thought"
    elif word_count < 300:
        length = "a longer reflection"
    else:
        length = "a long reflection"
    mood = entry.mood or "neutral"
    # Sensitive-content guard: do NOT echo the opening text for
    # low/rough moods. The narration is about the entry, not
    # of the entry. This is the v3.0 design note's "grief / mental
    # health" risk category. See SPEC_V3_PRIVATE_SUITE.md section 3.
    if entry.mood in ("low", "rough"):
        return f"{length.capitalize()} in a {entry.mood} mood. Topic: a reflective note."
    # Otherwise: opening phrase (first ~10 words, or first sentence)
    opening = " ".join(text.split()[:10])
    if len(opening) > 60:
        opening = opening[:57] + "..."
    return f"{length.capitalize()} in a {mood} mood. Opening: \"{opening}\""


def summaries_to_response(
    entries: list[JournalEntry],
) -> list[dict[str, Any]]:
    """Convert a list of entries to the API response shape."""
    return [
        {
            "id": _to_summary(e).__dict__,
        }
        for e in entries
    ]


def to_response_dict(entry: JournalEntry) -> dict[str, Any]:
    """Convert a single entry to its API response shape."""
    return _to_summary(entry).__dict__
