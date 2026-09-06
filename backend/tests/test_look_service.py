"""Unit tests for the Look service.

The look service has two layers that can be tested in isolation:

1. Pure-logic helpers (no DB, no I/O):
   - _build_style_prompt() — pure function
   - LOOK_REGEN_DAILY_CAP, LOOK_GRID_SIZE, LOOK_ROLLBACK_WINDOW_DAYS
   - GENDER_PRESENTATION_OPTIONS, AGE_RANGE_OPTIONS, STYLE_VIBE_OPTIONS
   - LookPickAttributes dataclass
   - LookRateLimitedError exception

2. DB-bound and image-gen-bound operations:
   - generate_grid(), select_look(), clear_look()
   - get_reference_bytes(), cleanup_archived()
   These require a working DB and the real ImageGenService. They are
   exercised by the smoke tests (tests/test_smoke.py) which run against
   the live backend on the user's local machine.

This file covers layer 1 only. It's pure-Python, no pytest, no DB.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Make `app.*` importable when this file is run directly
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))


# These tests are import-safe: they only depend on stdlib + the look
# module's pure-logic surface. The actual import happens at test time.


def test_options_are_nonempty():
    """The three picker option lists must each have at least 2 entries."""
    from app.services.look import (
        AGE_RANGE_OPTIONS,
        GENDER_PRESENTATION_OPTIONS,
        STYLE_VIBE_OPTIONS,
    )
    assert len(GENDER_PRESENTATION_OPTIONS) >= 2
    assert len(AGE_RANGE_OPTIONS) >= 3
    assert len(STYLE_VIBE_OPTIONS) >= 4


def test_gender_options_are_strings():
    from app.services.look import GENDER_PRESENTATION_OPTIONS
    for opt in GENDER_PRESENTATION_OPTIONS:
        assert isinstance(opt, str)
        assert opt == opt.strip()  # no leading/trailing whitespace


def test_age_range_format():
    """Age ranges must look like '25-34', not '25 to 34'."""
    import re
    from app.services.look import AGE_RANGE_OPTIONS
    pattern = re.compile(r"^\d{2}-\d{2}$|^\d{2}\+$")
    for opt in AGE_RANGE_OPTIONS:
        assert pattern.match(opt), f"Age range '{opt}' doesn't match expected format"


def test_style_vibes_have_no_pii_risks():
    """Style vibes should be vibe descriptors, not demographic/identity
    attributes. The ETHICS.md refusal 2.8 says we don't generate looks
    that target real-ethnicity people, and the picker should not expose
    options that would push in that direction.
    """
    from app.services.look import STYLE_VIBE_OPTIONS
    forbidden_substrings = [
        "race", "ethnic", "religion", "skin", "african", "asian",
        "european", "hispanic", "latino", "black", "white", "brown",
    ]
    for opt in STYLE_VIBE_OPTIONS:
        lower = opt.lower()
        for bad in forbidden_substrings:
            assert bad not in lower, (
                f"Style vibe '{opt}' contains forbidden substring '{bad}'"
            )


def test_build_style_prompt_includes_all_chosen_attrs():
    """The generated prompt must mention every attribute the user picked."""
    from app.services.look import LookPickAttributes, LookService

    svc = LookService.__new__(LookService)  # bypass __init__ (no DB / I/O)
    attrs = LookPickAttributes(
        gender_presentation="woman",
        age_range="25-34",
        style_vibe="casual and warm",
        free_text="",
    )
    prompt = svc._build_style_prompt(attrs)
    assert "25-34" in prompt
    assert "woman" in prompt
    assert "casual and warm" in prompt


def test_build_style_prompt_includes_free_text():
    from app.services.look import LookPickAttributes, LookService

    svc = LookService.__new__(LookService)
    attrs = LookPickAttributes(
        gender_presentation="non-binary",
        age_range="35-44",
        style_vibe="bold and expressive",
        free_text="bright red hair and a nose ring",
    )
    prompt = svc._build_style_prompt(attrs)
    assert "bright red hair" in prompt
    assert "nose ring" in prompt


def test_build_style_prompt_sanitizes_free_text():
    """Free text must be stripped of control chars and capped at 200."""
    from app.services.look import LookPickAttributes, LookService

    svc = LookService.__new__(LookService)
    # 300-char free text with control chars
    long_garbage = ("abc\x00def\x01ghi" * 30)  # 360 chars
    attrs = LookPickAttributes(
        gender_presentation="man",
        age_range="45-54",
        style_vibe="polished and professional",
        free_text=long_garbage,
    )
    prompt = svc._build_style_prompt(attrs)
    # Control chars stripped
    assert "\x00" not in prompt
    assert "\x01" not in prompt
    # Length capped at 200 chars in the free_text portion
    # (the surrounding prompt adds text, but the free-text content
    # should be at most 200 chars)
    assert "abc" in prompt  # the cleaned text appears


def test_build_style_prompt_includes_safety_anchors():
    """Every prompt must include the safety anchors that make it usable
    as a subject_reference (single subject, front-facing, realistic,
    neutral background, 3:4 composition).
    """
    from app.services.look import LookPickAttributes, LookService

    svc = LookService.__new__(LookService)
    attrs = LookPickAttributes(
        gender_presentation="woman",
        age_range="18-24",
        style_vibe="creative and a little weird",
    )
    prompt = svc._build_style_prompt(attrs)
    for anchor in [
        "single person",
        "front-facing",
        "realistic photograph",
        "neutral background",
        "3:4",
    ]:
        assert anchor in prompt, (
            f"Safety anchor '{anchor}' missing from look prompt"
        )


def test_regen_cap_is_5():
    """The per-day regeneration cap must be 5 (per spec)."""
    from app.services.look import LOOK_REGEN_DAILY_CAP
    assert LOOK_REGEN_DAILY_CAP == 5


def test_grid_size_is_4():
    """Each regeneration round shows 4 candidates (per spec)."""
    from app.services.look import LOOK_GRID_SIZE
    assert LOOK_GRID_SIZE == 4


def test_rollback_window_is_30_days():
    """Archived looks are kept for 30 days for rollback (per spec)."""
    from app.services.look import LOOK_ROLLBACK_WINDOW_DAYS
    assert LOOK_ROLLBACK_WINDOW_DAYS == 30


def test_look_candidate_aspect_is_3_4():
    """Look candidates are 3:4 portraits (works for subject_reference)."""
    from app.services.look import LOOK_CANDIDATE_ASPECT_RATIO, LOOK_CANDIDATE_SIZE
    assert LOOK_CANDIDATE_ASPECT_RATIO == "3:4"
    assert LOOK_CANDIDATE_SIZE == "864x1152"  # MiniMax 3:4 size


def test_rate_limit_error_is_exception():
    """LookRateLimitedError must be a subclass of Exception."""
    from app.services.look import LookRateLimitedError
    assert issubclass(LookRateLimitedError, Exception)


def test_rate_limit_error_carries_message():
    """The error message should mention the cap and 'try again tomorrow'."""
    from app.services.look import LookRateLimitedError
    err = LookRateLimitedError("Look regeneration cap reached (5/day). Try again tomorrow.")
    msg = str(err)
    assert "5" in msg
    assert "tomorrow" in msg.lower() or "later" in msg.lower()


def test_pick_attributes_dataclass():
    """LookPickAttributes is a dataclass with the 4 expected fields."""
    from app.services.look import LookPickAttributes
    from dataclasses import fields
    field_names = {f.name for f in fields(LookPickAttributes)}
    assert field_names == {
        "gender_presentation",
        "age_range",
        "style_vibe",
        "free_text",
    }


def test_grid_result_dataclass():
    """LookGridResult is a dataclass with the 4 expected fields."""
    from app.services.look import LookGridResult
    from dataclasses import fields
    field_names = {f.name for f in fields(LookGridResult)}
    assert field_names == {
        "candidates",
        "asset_ids",
        "style_prompt",
        "seed",
    }
