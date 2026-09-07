"""Unit tests for the Exporter service (v3.1.0).

Pure-logic surface: no DB, no ffmpeg, no LLM. Tests focus on
the format renderers (markdown, html, pdf) and the data assembly
helper. Real export tests run on the user's local machine.
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))


def _sample_export_data():
    """A small but realistic ExportData for the tests."""
    from app.services.exporter import ExportData
    return ExportData(
        user={
            "id": "00000000-0000-0000-0000-000000000001",
            "email": "pat@example.com",
            "name": "Pat",
            "telegram_id": 12345,
            "telegram_username": "pat_test",
            "created_at": "2026-09-01T10:00:00+00:00",
            "last_active_at": "2026-09-06T15:00:00+00:00",
            "last_login_at": "2026-09-06T15:00:00+00:00",
            "tier": "free",
            "messages_this_month": 12,
        },
        twin={
            "id": "00000000-0000-0000-0000-000000000002",
            "name": "Echo",
            "persona_summary": "A warm, reflective companion.",
            "persona_traits": {"humor": "dry", "pace": "slow"},
            "default_voice_id": "English_Trustworth_Man",
            "current_voice_id": "English_Trustworth_Man",
            "current_voice_name": "Trustworthy Man",
            "total_messages": 47,
            "memory_count": 3,
            "created_at": "2026-09-01T10:00:00+00:00",
        },
        conversations=[
            {
                "id": "c1",
                "started_at": "2026-09-05T10:00:00+00:00",
                "ended_at": "2026-09-05T10:15:00+00:00",
                "message_count": 4,
                "topic_summary": "Weekend plans",
                "user_rating": 5,
                "turns": [
                    {
                        "id": "t1",
                        "user_text": "What are you up to this weekend?",
                        "twin_text": "Thinking about going for a walk. You?",
                        "twin_voice_id": "English_Trustworth_Man",
                        "user_rating": None,
                        "user_feedback": None,
                        "created_at": "2026-09-05T10:00:00+00:00",
                    },
                    {
                        "id": "t2",
                        "user_text": "Hiking maybe.",
                        "twin_text": "Nice. Where?",
                        "twin_voice_id": "English_Trustworth_Man",
                        "user_rating": 5,
                        "user_feedback": None,
                        "created_at": "2026-09-05T10:05:00+00:00",
                    },
                ],
            },
        ],
        memories=[
            {
                "id": "m1",
                "content": "User enjoys hiking on weekends.",
                "category": "preference",
                "confidence": 0.9,
                "source_type": "conversation",
                "is_pinned": True,
                "access_count": 3,
                "created_at": "2026-09-05T10:05:00+00:00",
            },
            {
                "id": "m2",
                "content": "User lives in the Pacific Northwest.",
                "category": "fact",
                "confidence": 0.95,
                "source_type": "questionnaire",
                "is_pinned": False,
                "access_count": 1,
                "created_at": "2026-09-01T10:00:00+00:00",
            },
        ],
        voice_profiles=[
            {
                "id": "v1",
                "name": "Default",
                "voice_id": "English_Trustworth_Man",
                "voice_name": "Trustworthy Man",
                "speed": 1.0,
                "pitch": 0,
                "is_default": True,
                "created_at": "2026-09-01T10:00:00+00:00",
            },
        ],
        refresh_tokens_metadata=[],
        exported_at="2026-09-06T15:00:00+00:00",
        schema_version="1.0",
    )


def test_assemble_export_data_round_trip():
    """The assemble helper preserves the input fields."""
    from app.services.exporter import assemble_export_data
    data = assemble_export_data(
        user_dict={"email": "pat@example.com"},
        twin_dict={"name": "Echo"},
        conversations=[{"id": "c1"}],
        memories=[{"id": "m1"}],
        voice_profiles=[],
        refresh_tokens=[],
    )
    assert data.user["email"] == "pat@example.com"
    assert data.twin["name"] == "Echo"
    assert len(data.conversations) == 1
    assert len(data.memories) == 1


def test_markdown_export_is_valid_zip():
    """The markdown export produces a valid zip with the expected files."""
    from app.services.exporter import render_markdown
    data = _sample_export_data()
    out = render_markdown(data)
    assert isinstance(out, bytes)
    assert len(out) > 0
    # Open the zip and check the expected files exist
    import io
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        names = zf.namelist()
    assert "README.md" in names
    assert "persona.md" in names
    assert "memories.md" in names
    assert "voice_profiles.md" in names
    assert "conversations/README.md" in names
    # The conversation file should be in there too
    conv_files = [n for n in names if n.startswith("conversations/") and n.endswith(".md") and n != "conversations/README.md"]
    assert len(conv_files) == 1


def test_markdown_export_includes_disclaimer():
    """The export must include the ETHICS.md disclosure string."""
    from app.services.exporter import render_markdown
    out = render_markdown(_sample_export_data())
    import io
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        with zf.open("README.md") as f:
            content = f.read().decode("utf-8")
    assert "This data is yours" in content
    assert "AI-generated" in content
    assert "v3.1.0" in content


def test_markdown_export_persona_includes_traits():
    """Persona.md should list the traits from the twin config."""
    from app.services.exporter import render_markdown
    out = render_markdown(_sample_export_data())
    import io
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        with zf.open("persona.md") as f:
            content = f.read().decode("utf-8")
    assert "Echo" in content
    assert "humor" in content
    assert "dry" in content


def test_markdown_export_memories_grouped_by_category():
    """Memories should be grouped by category in the markdown export."""
    from app.services.exporter import render_markdown
    out = render_markdown(_sample_export_data())
    import io
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        with zf.open("memories.md") as f:
            content = f.read().decode("utf-8")
    assert "Preference" in content or "preference" in content
    assert "Fact" in content or "fact" in content
    # Pinned memory should be marked
    assert "hiking" in content
    assert "pinned" in content.lower() or "📌" in content


def test_markdown_export_conversation_has_both_sides():
    """Each conversation file should show both user and twin text."""
    from app.services.exporter import render_markdown
    out = render_markdown(_sample_export_data())
    import io
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        names = zf.namelist()
        conv_file = [n for n in names if n.startswith("conversations/") and n.endswith(".md") and n != "conversations/README.md"][0]
        with zf.open(conv_file) as f:
            content = f.read().decode("utf-8")
    assert "Weekend plans" in content or "hiking" in content
    assert "You:" in content or "**You" in content
    assert "Twin:" in content or "**Twin" in content


def test_markdown_export_handles_empty_account():
    """A user with no conversations / no memories should still get
    a valid zip with empty-state placeholders."""
    from app.services.exporter import assemble_export_data, render_markdown
    data = assemble_export_data(
        user_dict={"email": "fresh@example.com", "name": "Fresh",
                   "created_at": "2026-09-06T10:00:00+00:00"},
        twin_dict=None,
        conversations=[],
        memories=[],
        voice_profiles=[],
        refresh_tokens=[],
    )
    out = render_markdown(data)
    import io
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        names = zf.namelist()
    # The conversations README and memories.md should still be there
    assert "conversations/README.md" in names
    assert "memories.md" in names
    # And the conversations README should say "no conversations"
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        with zf.open("conversations/README.md") as f:
            content = f.read().decode("utf-8")
    assert "No conversations" in content


def test_html_export_is_self_contained():
    """The HTML export is a single file (no external CSS/JS)."""
    from app.services.exporter import render_html
    out = render_html(_sample_export_data())
    assert isinstance(out, bytes)
    text = out.decode("utf-8")
    # No external references
    assert "http://" not in text.replace("http://www.w3.org", "")  # SVG namespace is OK
    assert "<link rel=" not in text  # no external stylesheets
    assert "<script src=" not in text  # no external scripts
    # Self-contained inline styles
    assert "<style>" in text


def test_html_export_includes_user_data():
    """The HTML export should render the user's name and email."""
    from app.services.exporter import render_html
    out = render_html(_sample_export_data())
    text = out.decode("utf-8")
    assert "pat@example.com" in text
    assert "Echo" in text
    assert "Pat" in text


def test_html_export_escapes_dangerous_content():
    """User-provided text containing HTML/JS must be escaped, not
    rendered. This is a security test."""
    from app.services.exporter import assemble_export_data, render_html
    data = assemble_export_data(
        user_dict={"email": "pat@example.com",
                   "name": "<script>alert('xss')</script>",
                   "created_at": "2026-09-06T10:00:00+00:00"},
        twin_dict=None,
        conversations=[{
            "id": "c1",
            "started_at": "2026-09-06T10:00:00+00:00",
            "ended_at": None,
            "topic_summary": "<img src=x onerror=alert(1)>",
            "turns": [{
                "id": "t1",
                "user_text": "Hello <b>world</b>",
                "twin_text": "Hi <script>bad()</script> there",
                "twin_voice_id": "x",
                "created_at": "2026-09-06T10:00:00+00:00",
            }],
        }],
        memories=[],
        voice_profiles=[],
        refresh_tokens=[],
    )
    out = render_html(data)
    text = out.decode("utf-8")
    # Raw script tags must not be present
    assert "<script>alert('xss')</script>" not in text
    assert "<script>bad()</script>" not in text
    # The escaped versions SHOULD be present
    assert "&lt;script&gt;" in text
    assert "&lt;b&gt;world&lt;/b&gt;" in text


def test_html_export_includes_disclaimer():
    """The HTML export must include the disclosure string."""
    from app.services.exporter import render_html
    out = render_html(_sample_export_data())
    text = out.decode("utf-8")
    assert "This data is yours" in text or "your data" in text.lower()
    assert "AI-generated" in text


def test_pdf_export_returns_bytes():
    """The PDF export produces bytes (either a real PDF or the fallback)."""
    from app.services.exporter import render_pdf
    out = render_pdf(_sample_export_data())
    assert isinstance(out, bytes)
    assert len(out) > 100
    # Real PDF starts with %PDF; fallback also does
    assert out[:4] == b"%PDF"


def test_pdf_export_includes_user_email():
    """The PDF export should include the user's email (sanitized for latin-1)."""
    from app.services.exporter import render_pdf
    out = render_pdf(_sample_export_data())
    text = out.decode("latin-1", errors="replace")
    assert "pat@example.com" in text


def test_pdf_export_includes_twin_name():
    """The PDF export should include the twin's name."""
    from app.services.exporter import render_pdf
    out = render_pdf(_sample_export_data())
    text = out.decode("latin-1", errors="replace")
    assert "Echo" in text


def test_safe_pdf_text_replaces_smart_quotes():
    """fpdf2's default Helvetica is latin-1, so we sanitize smart
    quotes / em-dashes / unicode arrows."""
    from app.services.exporter import _safe_pdf_text
    # Use \uXXXX escapes so the test file itself is ASCII-clean
    s = "He said \u2014 \u201Chi\u201D \u2022 go \u2192 there"
    out = _safe_pdf_text(s)
    # Smart quotes, em-dash, bullet, right-arrow should all be replaced
    assert "\u2014" not in out  # em-dash replaced
    assert "\u201C" not in out  # left double quote replaced
    assert "\u201D" not in out  # right double quote replaced
    assert "\u2022" not in out  # bullet replaced
    assert "\u2192" not in out  # right arrow replaced
    # Plain ASCII content preserved
    assert "He said" in out
    assert "hi" in out
    assert "go" in out
    assert "there" in out


def test_safe_pdf_text_handles_empty_string():
    from app.services.exporter import _safe_pdf_text
    assert _safe_pdf_text("") == ""


def test_safe_pdf_text_handles_none():
    """None should be tolerated (returns empty string)."""
    from app.services.exporter import _safe_pdf_text
    assert _safe_pdf_text(None) == ""  # type: ignore[arg-type]


def test_safe_filename_alphanumeric():
    """The conversation filename slug is filesystem-safe."""
    from app.services.exporter import _safe_filename
    conv = {
        "started_at": "2026-09-05T10:00:00+00:00",
        "topic_summary": "Hello, world! / With slashes & stuff?",
    }
    name = _safe_filename(conv)
    assert "/" not in name
    assert "?" not in name
    assert "&" not in name
    assert " " not in name
    assert name.startswith("2026-09-05_")


def test_safe_filename_falls_back_on_empty_topic():
    """If the topic is empty, the slug should be 'conversation'."""
    from app.services.exporter import _safe_filename
    conv = {"started_at": "2026-09-05T10:00:00+00:00", "topic_summary": ""}
    name = _safe_filename(conv)
    assert "conversation" in name


def test_export_disclaimer_includes_version():
    """The disclaimer string is parameterized by app version."""
    from app.services.exporter import EXPORT_DISCLAIMER
    assert "{version}" in EXPORT_DISCLAIMER
    assert "This data is yours" in EXPORT_DISCLAIMER
    assert "AI-generated" in EXPORT_DISCLAIMER
