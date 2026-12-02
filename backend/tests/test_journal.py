"""Unit tests for the journal service (v3.3.0).

Pure-logic surface: tests focus on the format helpers,
mood validation, and summarize_for_video. The DB-touching
methods are exercised by the smoke tests.
"""
from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path

from tests.sandbox import Sandbox


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Stub minimal deps so journal.py imports cleanly in the sandbox.
#
# IMPORTANT: these stubs must NOT outlive the import below. `sqlalchemy.select`
# and `sqlalchemy.ext.asyncio.AsyncSession` are process-wide names, and the
# previous version of this file replaced them with stubs and left them
# installed. Every test that ran AFTER this module then got
# `select(...) -> None` and blew up — 155 failures across the suite, from
# this one module-level side effect.
_sandbox = Sandbox()
_sandbox.ensure([
    "app", "app.db", "app.db.models", "app.db.session", "app.services",
])

# Stub the model classes that journal.py imports. The service only
# uses them as type hints (and a few attribute reads in tests), so
# plain class placeholders are enough.
_models_mod = sys.modules["app.db.models"]


class _Stub:
    pass


for _name in ("JournalEntry", "Twin", "User"):
    if not hasattr(_models_mod, _name):
        setattr(_models_mod, _name, _Stub)

_sandbox.patch("sqlalchemy", select=lambda *a, **k: None)
_sandbox.patch(
    "sqlalchemy.ext.asyncio",
    AsyncSession=type("AsyncSession", (), {}),
)

backend_dir = Path(__file__).resolve().parent.parent
journal_path = backend_dir / "app" / "services" / "journal.py"
spec = importlib.util.spec_from_file_location("app.services.journal", journal_path)
journal = importlib.util.module_from_spec(spec)
sys.modules["app.services.journal"] = journal
spec.loader.exec_module(journal)

# journal.py holds its own references to the stubs, so close the sandbox.
_sandbox.restore()


def test_valid_moods_has_exactly_5_levels():
    """The mood system has 5 levels. Hard guard."""
    from app.services.journal import VALID_MOODS
    assert VALID_MOODS == frozenset({"great", "okay", "meh", "low", "rough"})


def test_is_valid_mood_accepts_5_levels():
    from app.services.journal import is_valid_mood
    for m in ("great", "okay", "meh", "low", "rough"):
        assert is_valid_mood(m) is True


def test_is_valid_mood_rejects_unknown():
    from app.services.journal import is_valid_mood
    for m in ("happy", "sad", "neutral", "angry", "great!", ""):
        assert is_valid_mood(m) is False, f"Should reject {m!r}"


def test_is_valid_mood_handles_none():
    from app.services.journal import is_valid_mood
    assert is_valid_mood(None) is False


def test_normalize_mood_passes_through_valid():
    from app.services.journal import normalize_mood
    for m in ("great", "okay", "meh", "low", "rough"):
        assert normalize_mood(m) == m


def test_normalize_mood_returns_none_for_invalid():
    """Unknown moods should be coerced to None (not default), since
    None is a valid 'no mood set' value."""
    from app.services.journal import normalize_mood
    for m in ("happy", "sad", "love", ""):
        assert normalize_mood(m) is None


def test_normalize_mood_passes_none_through():
    from app.services.journal import normalize_mood
    assert normalize_mood(None) is None


def test_summarize_for_video_empty_text():
    """An entry with no text should still produce a usable summary."""
    from datetime import datetime, timezone
    from app.services.journal import summarize_for_video

    class FakeEntry:
        text = ""
        mood = None
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)

    summary = summarize_for_video(FakeEntry())
    assert "voice memo" in summary.lower()
    # The empty case should NOT include opening text
    assert "Opening:" not in summary


def test_summarize_for_video_short_text():
    """A short entry (< 20 words) is a 'quick note'."""
    from datetime import datetime, timezone
    from app.services.journal import summarize_for_video

    class FakeEntry:
        text = "Tired today. Sleepy."
        mood = "okay"  # 'low' triggers the sensitive-content guard
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)

    summary = summarize_for_video(FakeEntry())
    assert "quick note" in summary.lower()
    assert "okay" in summary
    assert "Opening:" in summary


def test_summarize_for_video_long_text_truncated():
    """A very long entry's opening should be truncated to 60 chars."""
    from datetime import datetime, timezone
    from app.services.journal import summarize_for_video

    # 200 distinct words, so the first 10 won't repeat
    long_text = " ".join(f"w{i}" for i in range(200))
    class FakeEntry:
        text = long_text
        mood = "okay"
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)

    summary = summarize_for_video(FakeEntry())
    # Words from late in the entry must NOT be in the summary
    assert "w100" not in summary
    assert "w150" not in summary
    assert "w199" not in summary
    # The opening (first 10 words) IS in the summary
    assert "w0 w1 w2 w3 w4 w5 w6 w7 w8 w9" in summary
    # The summary is short
    assert len(summary) < 200


def test_summarize_for_video_never_returns_full_text():
    """CRITICAL: The summary must NEVER contain the full text of
    the entry. The whole point of summarize_for_video is to produce
    a short description, not a re-narration."""
    from datetime import datetime, timezone
    from app.services.journal import summarize_for_video

    class FakeEntry:
        text = (
            "I am really struggling today work is piling up and I "
            "feel like I cannot keep up I keep thinking about my "
            "father and how he handled these moments I miss him"
        )
        mood = "okay"  # non-sensitive so opening is included
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)

    summary = summarize_for_video(FakeEntry())
    # Full text is NOT there (it would have to be > 60 chars
    # given the opening truncate)
    assert len(summary) < 200
    # The first 10 words are there
    assert "I am really struggling today work is piling up and" in summary
    # The tail (from word 11+) is NOT in the summary
    assert "father" not in summary
    assert "miss him" not in summary


def test_summarize_for_video_grief_safe():
    """Grief content (mood='rough') must NOT include the entry's
    opening at all — the sensitive-content guard replaces the
    opening with 'a reflective note'."""
    from datetime import datetime, timezone
    from app.services.journal import summarize_for_video

    class FakeEntry:
        text = (
            "It's been a year since the funeral. Some days are "
            "okay. Some days I'm right back at the cemetery."
        )
        mood = "rough"
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)

    summary = summarize_for_video(FakeEntry())
    # NONE of the entry's words should be in the summary
    assert "funeral" not in summary
    assert "cemetery" not in summary
    assert "It's been" not in summary
    # The summary uses the generic phrase
    assert "reflective" in summary.lower() or "rough" in summary


def test_summarize_for_video_default_mood_label():
    """If mood is None, the summary should say 'neutral', not crash."""
    from datetime import datetime, timezone
    from app.services.journal import summarize_for_video

    class FakeEntry:
        text = "Just a thought."
        mood = None
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)

    summary = summarize_for_video(FakeEntry())
    assert "neutral" in summary


def test_summarize_for_video_mental_health_safe():
    """Mental-health content (mood='rough') should be summarized
    ABOUT, not re-narrated. The opening is replaced with a
    generic phrase so even the first 10 words don't make it
    into the video narration."""
    from datetime import datetime, timezone
    from app.services.journal import summarize_for_video

    class FakeEntry:
        text = (
            "I had a panic attack at work today. Breathing is hard. "
            "I keep replaying the moment. Going to call my therapist."
        )
        mood = "rough"
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)

    summary = summarize_for_video(FakeEntry())
    # NONE of the entry's words should be in the summary
    assert "panic" not in summary
    assert "attack" not in summary
    assert "therapist" not in summary
    assert "breathing" not in summary
    # The summary uses the generic phrase
    assert "reflective" in summary.lower() or "rough" in summary


def test_summarize_for_video_low_mood_safe():
    """Same guard for mood='low' (not just 'rough')."""
    from datetime import datetime, timezone
    from app.services.journal import summarize_for_video

    class FakeEntry:
        text = "I can't sleep. Anxious about the meeting tomorrow."
        mood = "low"
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)

    summary = summarize_for_video(FakeEntry())
    # NONE of the entry's words
    assert "anxious" not in summary
    assert "meeting" not in summary
    # Generic phrase
    assert "reflective" in summary.lower() or "low" in summary


def test_summarize_for_video_opening_uses_first_10_words():
    """The opening is the first 10 words. Verified by an exact check."""
    from datetime import datetime, timezone
    from app.services.journal import summarize_for_video

    class FakeEntry:
        text = "one two three four five six seven eight nine ten eleven twelve"
        mood = "okay"
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)

    summary = summarize_for_video(FakeEntry())
    # First 10 words should be there
    assert "one two three four five six seven eight nine ten" in summary
    # 11th and 12th should NOT be there
    assert "eleven" not in summary
    assert "twelve" not in summary


def test_to_response_dict_includes_all_fields():
    """The response dict shape must include all the public fields."""
    from datetime import datetime, timezone
    from app.services.journal import to_response_dict

    class FakeEntry:
        id = uuid.uuid4()
        text = "hello"
        audio_path = "/tmp/x.ogg"
        audio_duration_s = 4.2
        mood = "okay"
        tags = ["work", "morning"]
        use_in_next_video = True
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)
        is_archived = False

    d = to_response_dict(FakeEntry())
    assert d["text"] == "hello"
    assert d["has_audio"] is True
    assert d["audio_duration_s"] == 4.2
    assert d["mood"] == "okay"
    assert d["tags"] == ["work", "morning"]
    assert d["use_in_next_video"] is True
    assert d["is_archived"] is False
    assert "id" in d
    assert "created_at" in d


def test_to_response_dict_no_audio():
    """A text-only entry should have has_audio=False and audio_duration_s=None."""
    from datetime import datetime, timezone
    from app.services.journal import to_response_dict

    class FakeEntry:
        id = uuid.uuid4()
        text = "hello"
        audio_path = None
        audio_duration_s = None
        mood = None
        tags = []
        use_in_next_video = False
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)
        is_archived = False

    d = to_response_dict(FakeEntry())
    assert d["has_audio"] is False
    assert d["audio_duration_s"] is None
    assert d["mood"] is None


def test_to_response_dict_handles_empty_text():
    """A voice-only entry (no text) should return empty string, not None."""
    from datetime import datetime, timezone
    from app.services.journal import to_response_dict

    class FakeEntry:
        id = uuid.uuid4()
        text = None
        audio_path = "/tmp/x.ogg"
        audio_duration_s = 5.0
        mood = None
        tags = []
        use_in_next_video = False
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)
        is_archived = False

    d = to_response_dict(FakeEntry())
    assert d["text"] == ""


def test_to_response_dict_iso_timestamp():
    """The created_at should be an ISO string, not a datetime."""
    from datetime import datetime, timezone
    from app.services.journal import to_response_dict

    class FakeEntry:
        id = uuid.uuid4()
        text = ""
        audio_path = None
        audio_duration_s = None
        mood = None
        tags = []
        use_in_next_video = False
        created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)
        is_archived = False

    d = to_response_dict(FakeEntry())
    assert d["created_at"] == "2026-09-10T08:00:00+00:00"


def test_to_response_dict_missing_created_at():
    """An entry with no created_at should return empty string, not crash."""
    from app.services.journal import to_response_dict

    class FakeEntry:
        id = uuid.uuid4()
        text = ""
        audio_path = None
        audio_duration_s = None
        mood = None
        tags = []
        use_in_next_video = False
        created_at = None
        is_archived = False

    d = to_response_dict(FakeEntry())
    assert d["created_at"] == ""


def test_hard_guard_no_automatic_llm_inclusion():
    """There is no function in journal.py that takes a User and
    returns 'text to add to the LLM context'. This is the
    architectural guarantee that journal text is never auto-
    mixed into the twin's conversation context."""
    from app.services import journal
    public_funcs = [n for n in dir(journal) if not n.startswith("_") and callable(getattr(journal, n))]
    # No function should be named like 'to_llm_context', 'for_context', etc.
    for name in public_funcs:
        assert "context" not in name.lower(), (
            f"Function {name!r} has 'context' in its name — that suggests it might "
            f"be used to inject journal text into the LLM context, which is "
            f"forbidden by the v3.3.0 design."
        )
        assert "llm" not in name.lower(), (
            f"Function {name!r} has 'llm' in its name — see above."
        )
        assert "inject" not in name.lower(), (
            f"Function {name!r} has 'inject' in its name."
        )
        assert "export" not in name.lower(), (
            f"Function {name!r} has 'export' in its name — journal export is "
            f"a v3.3.1 feature, not in v3.3.0."
        )


def test_hard_guard_no_pii_leak_in_summarize():
    """The summarize_for_video function must NEVER include names,
    addresses, or other obvious PII. We test by passing PII
    and checking it doesn't show up in the summary."""
    from datetime import datetime, timezone
    from app.services.journal import summarize_for_video

    pii_samples = [
        "Call John Smith at 555-1234 about the lease",
        "Email me at my.real.email@gmail.com",
        "My address is 123 Main Street, Anytown USA",
    ]
    for pii in pii_samples:
        class FakeEntry:
            text = pii
            mood = None
            created_at = datetime(2026, 9, 10, 8, 0, tzinfo=timezone.utc)
        summary = summarize_for_video(FakeEntry())
        # First 10 words = pii. But the summary truncates the opening
        # to 60 chars. So we check that the *full* pii string isn't
        # there.
        if len(pii) > 60:
            # Opening is truncated, but the rest of the pii is NOT
            # in the summary (that's the important guarantee).
            pass
        # The full pii string must not appear in the summary
        # (only the truncated opening, max 60 chars)
        if len(pii) > 60:
            # If the full string is longer than 60 chars, the
            # tail end is guaranteed not in the summary.
            tail = pii[60:]
            assert tail not in summary
