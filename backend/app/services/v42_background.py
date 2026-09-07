"""v4.2.0 unified background services.

Wires together:
- TaskScheduler (background task execution)
- ProactiveFlow scheduler (multi-message state machines)
- SkillEvaluator (already invoked per-turn in twin.py, but here
  we expose the per-user preference accessor + proposal-spawner)

Hard rules (enforced + tested in test_v42_background.py):
1. All 3 services use the v3.8.0 1-ping/week cap for outgoing
   ProactiveFlow messages.
2. All 3 services poll at 60s intervals (no fan-out for v4.2.0).
3. The proposal-spawner fires weekly (1-ping/week channel).
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Final

from app.services.proactive_flow import is_valid_trigger
from app.services.skill_evaluator import (
    GAP_SIGNAL_THRESHOLD,
    GAP_SIGNAL_WINDOW_DAYS,
    PROPOSAL_MAX_PER_USER_PER_MONTH,
    should_generate_proposal,
)


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# ProactiveFlow-spawning decisions
# ---------------------------------------------------------------------------

@dataclass
class ProactiveFlowCandidate:
    """A flow that the system is considering starting for the user."""
    trigger: str
    payload: dict[str, Any]
    reason: str


def is_candidate_valid(candidate: ProactiveFlowCandidate) -> bool:
    """Return True iff the candidate's trigger is a closed-set good
    reason. Bad / unknown reasons are dropped."""
    return is_valid_trigger(candidate.trigger)


# ---------------------------------------------------------------------------
# Skill-proposal generation (the weekly check)
# ---------------------------------------------------------------------------

def should_spawn_proposal_this_week(
    gap_signals_for_user_topic: list[datetime],
    proposals_this_month: int,
    now: datetime | None = None,
) -> bool:
    """Decide whether the SkillEvaluator should spawn a proposal
    THIS WEEK for this user.

    Combines:
    - Gap-signal threshold (3+ in 30 days)
    - Per-user monthly cap (3)
    - Weekly cadence (the scheduler runs once per week)

    For v4.2.0 we use a simple threshold: if should_generate_proposal
    is true, this returns True. The weekly cadence is enforced by
    the scheduler's own rate limit.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    if proposals_this_month >= PROPOSAL_MAX_PER_USER_PER_MONTH:
        return False
    return should_generate_proposal(gap_signals_for_user_topic, proposals_this_month)


# ---------------------------------------------------------------------------
# The user's 1-ping/week envelope (shared with v3.8.0)
# ---------------------------------------------------------------------------

WEEKLY_PING_LIMIT: Final[int] = 1  # From v3.8.0
WEEKLY_PING_ENVELOPE_TYPES: Final[tuple[str, ...]] = (
    "proactive_flow_message",   # ProactiveFlows send their messages here
    "skill_proposal_spawn",     # SkillProposal appears here
    "memory_recall_needed",     # Existing v3.8.0 reason
    "user_asked_unanswered",    # v4.2.0 ProactiveFlow reason
    "user_mentioned_event",     # v4.2.0 ProactiveFlow reason
    "task_awaiting_user",       # v4.2.0 ProactiveFlow reason
    "user_inactive_too_long",   # v4.2.0 ProactiveFlow reason
    "skill_proposal_pending",   # v4.2.0 ProactiveFlow reason
)


def uses_weekly_ping_envelope(message_type: str) -> bool:
    """Return True iff the message_type goes through the v3.8.0
    1-ping/week channel. This is the single source of truth for
    which features count against the weekly cap."""
    return message_type in WEEKLY_PING_ENVELOPE_TYPES
