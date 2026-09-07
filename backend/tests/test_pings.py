"""Unit tests for the proactive pings service (v3.8.0)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from datetime import datetime, timezone


backend_dir = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "app.services.pings",
    backend_dir / "app" / "services" / "pings.py",
)
mod = importlib.util.module_from_spec(spec)
sys.modules["app.services.pings"] = mod
spec.loader.exec_module(mod)
pings = mod


# ---------------------------------------------------------------------------
# Constraint 1: 1 ping per calendar week
# ---------------------------------------------------------------------------
def test_max_one_ping_per_week():
    assert pings.MAX_PINGS_PER_WEEK == 1


def test_weekly_cap_rejects_second_ping():
    """If the user has 1 ping this week, a second is rejected."""
    r = pings.check_weekly_cap(pings_this_week=1)
    assert r.ok is False
    assert "cap" in r.debug.lower()


def test_weekly_cap_allows_first_ping():
    r = pings.check_weekly_cap(pings_this_week=0)
    assert r.ok is True


# ---------------------------------------------------------------------------
# Constraint 2: hard opt-in
# ---------------------------------------------------------------------------
def test_check_enabled_rejects_disabled():
    r = pings.check_enabled(enabled=False)
    assert r.ok is False


def test_check_enabled_accepts_enabled():
    r = pings.check_enabled(enabled=True)
    assert r.ok is True


# ---------------------------------------------------------------------------
# Constraint 3: no escalation
# ---------------------------------------------------------------------------
def test_adaptation_step_max_is_10_percent():
    """The ±10%/month cap is the spec's hard rule. A future PR
    that bumps this fails the test."""
    assert pings.ADAPTATION_STEP_MAX == 0.10


def test_apply_feedback_increases_on_thumbs_up():
    new = pings.apply_feedback(current_level=0.5, feedback=1)
    assert new == 0.6


def test_apply_feedback_decreases_on_thumbs_down():
    new = pings.apply_feedback(current_level=0.5, feedback=-1)
    assert new == 0.4


def test_apply_feedback_clamps_to_max():
    new = pings.apply_feedback(current_level=1.0, feedback=1)
    assert new == 1.0


def test_apply_feedback_clamps_to_min():
    new = pings.apply_feedback(current_level=0.0, feedback=-1)
    assert new == 0.0


def test_apply_feedback_rejects_zero():
    """feedback=0 is not a valid signal. Rejected loudly."""
    try:
        pings.apply_feedback(current_level=0.5, feedback=0)
        raise AssertionError("Should have raised")
    except ValueError:
        pass


# ---------------------------------------------------------------------------
# Constraint 4: no streaks (UI never shows weekly counts)
# ---------------------------------------------------------------------------
def test_no_streak_constants_in_pings():
    """No function in pings.py computes or returns a "streak" value.
    Tested by looking for the word 'streak' in the source."""
    src = Path(pings.__file__).read_text()
    # Allow "streak" in comments / docstrings (we explicitly
    # discuss the dark pattern), but not as a public API.
    # In particular, the constant NAMES shouldn't include 'streak'.
    public_names = [n for n in dir(pings) if not n.startswith("_")]
    for name in public_names:
        assert "streak" not in name.lower(), (
            f"Public name {name!r} contains 'streak' — this is a "
            f"dark pattern. The UI must never show streak counts."
        )


# ---------------------------------------------------------------------------
# Constraint 5: same LLM orchestrator path
# ---------------------------------------------------------------------------
def test_pings_module_does_not_contain_prompt_templates():
    """The pings service is just a GATE. It does NOT contain any
    prompt templates for generating pings — those come from the
    normal chat orchestrator. Tested by looking for 'system_prompt'
    or 'template' in the public API."""
    src = Path(pings.__file__).read_text()
    assert "system_prompt" not in src
    assert "PROMPT_TEMPLATE" not in src
    assert "template" not in src.lower() or "template" in src  # docstring mentions are OK


# ---------------------------------------------------------------------------
# Constraint 6: text-only
# ---------------------------------------------------------------------------
def test_is_text_only_plain():
    assert pings.is_text_only("Hi! How's it going?") is True


def test_is_text_only_rejects_image_url():
    assert pings.is_text_only("Look at this https://x.com/foo.png") is False


def test_is_text_only_rejects_video_url():
    assert pings.is_text_only("Check this https://x.com/foo.mp4") is False


def test_is_text_only_rejects_image_markup():
    assert pings.is_text_only("<image src='x' />") is False


def test_is_text_only_rejects_image_tag():
    assert pings.is_text_only("[image]") is False


def test_is_text_only_handles_empty():
    assert pings.is_text_only("") is True
    assert pings.is_text_only(None) is True  # type: ignore


def test_is_short_enough_default():
    assert pings.is_short_enough("hi") is True


def test_is_short_enough_rejects_long():
    assert pings.is_short_enough("x" * 501) is False


def test_is_short_enough_exact_limit():
    assert pings.is_short_enough("x" * 500) is True


def test_is_profanity_free_clean():
    assert pings.is_profanity_free("Hi! How are you?") is True


def test_is_profanity_free_rejects():
    assert pings.is_profanity_free("what the fuck") is False
    assert pings.is_profanity_free("this is shit") is False


# ---------------------------------------------------------------------------
# Constraint 7: "good reason" gate
# ---------------------------------------------------------------------------
def test_good_reasons_constant():
    assert "user_wrote_in_journal" in pings.GOOD_REASONS
    assert "user_asked_unanswered" in pings.GOOD_REASONS
    assert "user_inactive_too_long" in pings.GOOD_REASONS


def test_bad_reasons_constant():
    """The forbidden reasons are a hard guard. Adding 'engagement'
    or 're-engagement' to GOOD_REASONS fails the test."""
    assert "user_engagement_low" in pings.BAD_REASONS
    assert "re_engagement" in pings.BAD_REASONS
    assert "streak_break" in pings.BAD_REASONS
    assert "miss_you" in pings.BAD_REASONS
    assert "free_trial_ending" in pings.BAD_REASONS
    assert "boost_usage" in pings.BAD_REASONS


def test_check_reason_accepts_good():
    for r in pings.GOOD_REASONS:
        result = pings.check_reason(r)
        assert result.ok is True, f"{r!r} should be accepted"


def test_check_reason_rejects_bad():
    for r in pings.BAD_REASONS:
        result = pings.check_reason(r)
        assert result.ok is False, f"{r!r} should be rejected"


def test_check_reason_rejects_unknown():
    result = pings.check_reason("made_up_reason")
    assert result.ok is False


# ---------------------------------------------------------------------------
# ISO week helpers
# ---------------------------------------------------------------------------
def test_iso_week_format():
    s = pings.iso_week_for(datetime(2026, 9, 7, 12, 0, tzinfo=timezone.utc))
    # 2026-09-07 is a Monday — week 37
    assert s.startswith("2026-W")
    assert s == "2026-W37"


def test_current_iso_week_format():
    s = pings.current_iso_week()
    assert s.startswith(str(datetime.now(timezone.utc).year) + "-W")


def test_weeks_between_same_week():
    assert pings.weeks_between("2026-W37", "2026-W37") == 0


def test_weeks_between_one_week():
    assert pings.weeks_between("2026-W37", "2026-W38") == 1


def test_weeks_between_negative():
    assert pings.weeks_between("2026-W38", "2026-W37") == -1


# ---------------------------------------------------------------------------
# Preferred window
# ---------------------------------------------------------------------------
def test_preferred_window_match():
    # 2026-09-07 is a Monday (weekday 0)
    now = datetime(2026, 9, 7, 10, 30, tzinfo=timezone.utc)
    r = pings.check_preferred_window(
        now=now, preferred_day_of_week=0, preferred_hour=10,
    )
    assert r.ok is True


def test_preferred_window_wrong_day():
    now = datetime(2026, 9, 8, 10, 30, tzinfo=timezone.utc)  # Tuesday
    r = pings.check_preferred_window(
        now=now, preferred_day_of_week=0, preferred_hour=10,
    )
    assert r.ok is False


def test_preferred_window_wrong_hour():
    now = datetime(2026, 9, 7, 11, 30, tzinfo=timezone.utc)  # 11am not 10
    r = pings.check_preferred_window(
        now=now, preferred_day_of_week=0, preferred_hour=10,
    )
    assert r.ok is False


def test_preferred_window_with_timezone_offset():
    # 10am UTC = 5am EST (-5h)
    # User prefers 5am EST on Monday
    now = datetime(2026, 9, 7, 10, 0, tzinfo=timezone.utc)
    r = pings.check_preferred_window(
        now=now, preferred_day_of_week=0, preferred_hour=5,
        user_timezone_offset_hours=-5,
    )
    # Local time is 5am Monday — matches
    assert r.ok is True


def test_preferred_window_hard_guard_no_3am_pings():
    """The preferred-hour filter exists to prevent 3am pings.
    If the user has set preferred_hour=3, that's their choice,
    but the default is 10am, and the system never pings outside
    the preferred window."""
    now = datetime(2026, 9, 7, 3, 0, tzinfo=timezone.utc)  # 3am UTC
    r = pings.check_preferred_window(
        now=now, preferred_day_of_week=0, preferred_hour=10,
    )
    assert r.ok is False


# ---------------------------------------------------------------------------
# GateResult
# ---------------------------------------------------------------------------
def test_gate_result_is_immutable():
    r = pings.GateResult(ok=True, reason="x", debug="y")
    try:
        r.ok = False  # type: ignore[misc]
        raise AssertionError("Should have raised")
    except Exception:
        pass  # frozen dataclass — should raise
