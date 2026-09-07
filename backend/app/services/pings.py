"""Proactive pings service (v3.8.0). Pure logic.

Hard rules (enforced + tested in test_pings.py):
1. At most 1 ping per ISO calendar week.
2. Hard opt-in, default off.
3. No escalation (👍 doesn't lead to 2 pings).
4. No streaks (UI never shows weekly counts — see frontend).
5. Same LLM orchestrator path (this module is the gate; the
   LLM generation is done by the normal chat path).
6. Text-only.
7. "Good reason" gate.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Final

# Max pings per ISO calendar week. Hard cap.
MAX_PINGS_PER_WEEK: Final[int] = 1

# The feedback loop adaptation cap. Per the spec: ±10% per month.
# This is the maximum change the adaptation level can make in any
# 30-day window. The UI / API layer is responsible for enforcing
# the 30-day cap; this constant is the max step size.
ADAPTATION_STEP_MAX: Final[float] = 0.10

# The adaptation level is bounded between 0.0 and 1.0.
ADAPTATION_MIN: Final[float] = 0.0
ADAPTATION_MAX: Final[float] = 1.0

# The "good reason" gate returns one of these reasons.
GOOD_REASONS: Final[frozenset[str]] = frozenset({
    "user_wrote_in_journal",     # user added a journal entry recently
    "user_asked_unanswered",     # user asked a question we couldn't answer
    "user_inactive_too_long",    # user has been away for >14 days
    "memory_recall_needed",      # the twin has a memory the user might want to revisit
    "scheduled_reminder",        # user has a scheduled event via integrations (future)
})

# Forbidden "reasons" — these should NEVER trigger a ping. Hard
# guard. If you find yourself wanting to add a new one, read the
# design note first.
BAD_REASONS: Final[frozenset[str]] = frozenset({
    "user_engagement_low",       # "they haven't used the app, send a reminder"
    "re_engagement",             # "they might be churning"
    "streak_break",              # the streak-counting dark pattern
    "miss_you",                  # manufactured emotional pull
    "free_trial_ending",         # pay-to-engage pressure
    "boost_usage",               # "send more pings to make them use it more"
})


@dataclass(frozen=True)
class GateResult:
    """The result of the "good reason" gate."""
    ok: bool
    reason: str  # One of GOOD_REASONS if ok, "" otherwise
    debug: str   # Human-readable debug info


def iso_week_for(dt: datetime) -> str:
    """ISO 8601 calendar week string, e.g. "2026-W36"."""
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def current_iso_week() -> str:
    """The current ISO week (in UTC)."""
    return iso_week_for(datetime.now(timezone.utc))


def weeks_between(week_a: str, week_b: str) -> int:
    """Number of ISO weeks between two ISO week strings. Positive
    if week_b is later than week_a."""
    a = _parse_iso_week(week_a)
    b = _parse_iso_week(week_b)
    delta = b - a
    return delta.days // 7


def _parse_iso_week(s: str) -> datetime:
    """Parse an ISO week string back to a Monday datetime."""
    m = re.match(r"^(\d{4})-W(\d{1,2})$", s)
    if not m:
        raise ValueError(f"Invalid ISO week string: {s!r}")
    year = int(m.group(1))
    week = int(m.group(2))
    # ISO week 1 is the week containing the first Thursday of the year.
    # Compute the Monday of week 1, then add (week-1) weeks.
    fourth_jan = datetime(year, 1, 4, tzinfo=timezone.utc)
    week_1_monday = fourth_jan - timedelta(days=fourth_jan.weekday())
    return week_1_monday + timedelta(weeks=week - 1)


def check_weekly_cap(pings_this_week: int) -> GateResult:
    """Hard cap: at most 1 ping per ISO calendar week."""
    if pings_this_week >= MAX_PINGS_PER_WEEK:
        return GateResult(
            ok=False,
            reason="",
            debug=f"already {pings_this_week} ping(s) this week; cap is {MAX_PINGS_PER_WEEK}",
        )
    return GateResult(ok=True, reason="", debug="cap OK")


def check_reason(reason: str) -> GateResult:
    """Validate that the reason is a good reason (not a bad one)."""
    if reason in BAD_REASONS:
        return GateResult(
            ok=False,
            reason="",
            debug=f"reason {reason!r} is in the forbidden set",
        )
    if reason not in GOOD_REASONS:
        return GateResult(
            ok=False,
            reason="",
            debug=f"reason {reason!r} is not a recognized good reason",
        )
    return GateResult(ok=True, reason=reason, debug="reason OK")


def check_enabled(enabled: bool) -> GateResult:
    """The user must have explicitly enabled pings."""
    if not enabled:
        return GateResult(ok=False, reason="", debug="pings are not enabled")
    return GateResult(ok=True, reason="", debug="enabled")


def check_preferred_window(
    *,
    now: datetime,
    preferred_day_of_week: int,
    preferred_hour: int,
    user_timezone_offset_hours: float = 0.0,
) -> GateResult:
    """Check that `now` (in user's local time) is within the user's
    preferred day/hour window. The window is "this hour" — we don't
    ping at 3am just because the scheduler is awake.

    `preferred_day_of_week`: 0=Monday..6=Sunday
    `preferred_hour`: 0..23
    `user_timezone_offset_hours`: hours from UTC (e.g. -5 for EST)
    """
    # Convert UTC to user's local time
    local = now + timedelta(hours=user_timezone_offset_hours)
    if local.weekday() != preferred_day_of_week:
        return GateResult(
            ok=False, reason="",
            debug=f"today is weekday {local.weekday()}, user prefers {preferred_day_of_week}",
        )
    if local.hour != preferred_hour:
        return GateResult(
            ok=False, reason="",
            debug=f"current hour is {local.hour}, user prefers {preferred_hour}",
        )
    return GateResult(ok=True, reason="", debug="window OK")


def apply_feedback(
    *,
    current_level: float,
    feedback: int,  # +1 = good, -1 = bad
) -> float:
    """Apply a feedback signal to the adaptation level.

    👍 → +ADAPTATION_STEP_MAX (up to ADAPTATION_MAX)
    👎 → -ADAPTATION_STEP_MAX (down to ADAPTATION_MIN)
    """
    if feedback not in (-1, 1):
        raise ValueError(f"feedback must be -1 or 1, got {feedback}")
    delta = feedback * ADAPTATION_STEP_MAX
    new = current_level + delta
    return max(ADAPTATION_MIN, min(ADAPTATION_MAX, new))


def is_profanity_free(text: str) -> bool:
    """A ping must be free of profanity. Defensive check; the LLM
    shouldn't produce any, but we filter as a final guard."""
    if not text:
        return True
    profanity = {"shit", "fuck", "bitch", "asshole", "damn", "crap"}
    lower = text.lower()
    words = set(re.findall(r"[a-z']+", lower))
    return not (words & profanity)


def is_short_enough(text: str, max_chars: int = 500) -> bool:
    """A ping must be short. Long messages aren't pings — they're
    conversations."""
    return len(text) <= max_chars


def is_text_only(text: str) -> bool:
    """A ping must be text-only — no image URLs, no video, no
    file references."""
    if not text:
        return True
    forbidden = [
        r"https?://\S+\.(png|jpg|jpeg|gif|webp|mp4|mov|ogg|mp3)\b",
        r"<image|<video|<audio",
        r"\[image\]|\[video\]|\[audio\]",
    ]
    for p in forbidden:
        if re.search(p, text, re.IGNORECASE):
            return False
    return True
