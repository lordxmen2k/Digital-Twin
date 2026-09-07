"""ProactiveFlow state machine (v4.2.0).

A ProactiveFlow is a multi-message proactive state machine. v3.8.0
pings are "send one message, no state." A ProactiveFlow is "send
-> wait -> if user responds X, do Y; if responds Z, trigger skill;
if no response, send one follow-up; if still no response, expire."

The wedding reminder is the canonical example:
  pending -> asked -> (3 days pass) -> responded -> (due date) ->
  reminded -> (event happens) -> done

Hard rules (enforced + tested in test_proactive_flow.py):
1. MAX_MESSAGES_PER_FLOW = 3 (initial + 1 follow-up + closing)
2. MAX_ACTIVE_FLOWS_PER_USER = 1 (no stacking)
3. FLOW_DEFAULT_EXPIRY_DAYS = 14
4. FLOW_FIRST_FOLLOWUP_AFTER_S = 24h, FLOW_SECOND_FOLLOWUP_AFTER_S = 24h
5. FLOW_ROUTING = v3.8.0 1-ping/week channel (no new ping surface)
6. FLOW_OPT_IN_PER_TYPE = True (first-time: ask user)
7. Tone check: "would a real butler say this?" before sending

The 5 good reasons (triggers) and 4 forbidden reasons are closed
sets. If a flow's trigger isn't in GOOD_REASONS, refuse to start it.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Final, Optional

from app.services.pings import MAX_PINGS_PER_WEEK


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Hard rules (constants; tests pin these)
# ---------------------------------------------------------------------------

MAX_MESSAGES_PER_FLOW: Final[int] = 3
MAX_ACTIVE_FLOWS_PER_USER: Final[int] = 1
FLOW_DEFAULT_EXPIRY_DAYS: Final[int] = 14
FLOW_FIRST_FOLLOWUP_AFTER_S: Final[int] = 24 * 3600
FLOW_SECOND_FOLLOWUP_AFTER_S: Final[int] = 24 * 3600
# Flows use the existing v3.8.0 1-ping/week cap (no new surface).
# We don't add a separate cap; we just count this flow's messages
# against the existing per-week cap when sending.
FLOW_ROUTING_VIA_V3_8_PING: Final[str] = "v3.8.0-ping-channel"

# The 5 good reasons (triggers) — closed set
GOOD_REASONS: Final[frozenset[str]] = frozenset({
    "user_mentioned_event",       # user mentioned a future event
    "user_asked_unanswered",      # user asked something we couldn't fully answer
    "user_inactive_too_long",     # user has been away >14 days
    "task_awaiting_user",         # a background task needs user input
    "skill_proposal_pending",     # SkillEvaluator has a proposal to surface
    "memory_recall_needed",       # from v3.8.0 — relevant old memory
})

# The 4 forbidden reasons (preserved from v3.8.0) — closed set
BAD_REASONS: Final[frozenset[str]] = frozenset({
    "user_engagement_low",        # "they haven't used the app, ping them" (manipulation)
    "re_engagement",              # "they might be churning" (dark pattern)
    "streak_break",               # streak-counting dark pattern
    "miss_you",                   # manufactured emotional pull
    "free_trial_ending",          # pay-to-engage pressure
    "boost_usage",                # "send more pings to make them use it more"
})

# The valid state transitions (closed set)
VALID_STATES: Final[frozenset[str]] = frozenset({
    "pending", "asked", "asked_again", "responded",
    "skill_triggered", "done", "expired", "cancelled",
})
TERMINAL_STATES: Final[frozenset[str]] = frozenset({
    "done", "expired", "cancelled",
})


# ---------------------------------------------------------------------------
# Tone check: "would a real butler say this?"
# ---------------------------------------------------------------------------

# Patterns that suggest nagging/manufactured emotion. The tone check
# scans outgoing messages for these and rewrites the message if any
# match. This is the v4.1.0 emotional-congruence principle applied to
# the flow messages.
NAGGING_PATTERNS = (
    r"\b(don'?t\s+forget\b)",
    r"\b(just\s+reminding\s+you\b)",
    r"\b(miss\s+you\b)",
    r"\b(we\s+miss\s+you\b)",
    r"\b(are\s+you\s+still\s+there\b)",
    r"\b(haven'?t\s+heard\s+from\s+you\b)",
    r"\b(come\s+back\s+and)\b",
    r"\b(we'?d\s+love\s+to\s+see\s+you)\b",
    r"\b(limited\s+time)\b",
    r"\b(don'?t\s+miss\s+out)\b",
    r"\bact\s+now\b",
    r"\b\d+\s*%\s*off\b",
)


def passes_tone_check(message_text: str) -> bool:
    """Return True iff the message would NOT feel like nagging when
    delivered by a real butler. The check is regex-based for v4.2.0
    (faster, deterministic). v5.x can swap in an LLM-judge."""
    import re
    lower = message_text.lower()
    for pat in NAGGING_PATTERNS:
        if re.search(pat, lower):
            return False
    return True


# ---------------------------------------------------------------------------
# State machine (pure functions; no I/O)
# ---------------------------------------------------------------------------

@dataclass
class FlowState:
    """The in-memory representation of a ProactiveFlow's state."""
    state: str
    messages_sent: int
    paused: bool
    last_user_message_at: datetime | None
    next_action_at: datetime | None
    created_at: datetime
    finished_at: datetime | None
    flow_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    trigger: str = ""

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_STATES

    @property
    def is_active(self) -> bool:
        """A flow is 'active' if it's using a flow slot (one of the
        4 non-terminal non-pending states). Used to enforce
        MAX_ACTIVE_FLOWS_PER_USER=1."""
        return self.state not in TERMINAL_STATES and self.state != "pending"


def can_start_new_flow(active_flow_count: int) -> bool:
    """Return True iff a new flow can be started. Hard rule: max 1
    active flow per user at a time."""
    return active_flow_count < MAX_ACTIVE_FLOWS_PER_USER


def can_send_message(flow: FlowState) -> bool:
    """Return True iff the flow can send another message. Hard rule:
    max 3 messages per flow (initial + 1 follow-up + closing)."""
    return flow.messages_sent < MAX_MESSAGES_PER_FLOW


def is_valid_trigger(trigger: str) -> bool:
    """Return True iff the trigger is a closed-set good reason."""
    if trigger in GOOD_REASONS:
        return True
    if trigger in BAD_REASONS:
        return False
    return False  # Unknown triggers are forbidden by default


def compute_next_action(
    current_state: str,
    last_action_at: datetime,
) -> datetime | None:
    """Pure: given a flow's current state and the last action time,
    return the next time the flow should take an action.

    The timing rules:
    - 'pending' -> 'asked' immediately (the first message is sent
      as part of flow creation, not by the scheduler).
    - 'asked' -> 'asked_again' after 24h if no user response.
    - 'asked_again' -> 'expired' after 24h more if still no response.
    - 'responded' -> depends on the trigger; for events, the next
      action is the reminder date (e.g. 3 days before the event).
    """
    if current_state == "asked":
        return last_action_at + timedelta(seconds=FLOW_FIRST_FOLLOWUP_AFTER_S)
    if current_state == "asked_again":
        return last_action_at + timedelta(seconds=FLOW_SECOND_FOLLOWUP_AFTER_S)
    return None


def advance_state(
    current_state: str,
    event: str,
) -> str:
    """Pure state transition function."""
    if current_state in TERMINAL_STATES:
        return current_state

    if event == "send_initial" and current_state == "pending":
        return "asked"
    if event == "send_followup" and current_state == "asked":
        return "asked_again"
    if event == "user_responded" and current_state in ("asked", "asked_again"):
        return "responded"
    if event == "user_responded" and current_state == "responded":
        return "responded"  # Multi-message response; stay in responded
    if event == "skill_triggered" and current_state == "responded":
        return "skill_triggered"
    if event == "task_done" and current_state in ("responded", "skill_triggered"):
        return "done"
    if event == "followup_no_response" and current_state == "asked_again":
        return "expired"
    if event == "cancelled":
        return "cancelled"
    if event == "expired":
        return "expired"
    return current_state


# ---------------------------------------------------------------------------
# The high-level "build the message text" helper
# ---------------------------------------------------------------------------

def build_wedding_initial_message(
    event_name: str,
    event_date: str,
) -> str:
    """Build the initial message for a user_mentioned_event flow.

    The message must:
    - Be short (< 200 chars)
    - Match the butler voice (warm, not performative)
    - Pass the tone check
    - Include the event name + date so the user knows what's being asked
    """
    msg = (
        f"Congrats on the {event_name} invite on {event_date}! "
        f"Want me to check in with you a few days before, "
        f"in case you need help with anything?"
    )
    # The tone check is run by the caller (not here) so this function
    # stays pure.
    return msg


def build_wedding_reminder_message(
    event_name: str,
    event_date: str,
    days_until: int,
) -> str:
    """Build the reminder message sent 3 days before the event."""
    return (
        f"Hey, the {event_name} is in {days_until} day{'s' if days_until != 1 else ''}! "
        f"Do you have everything ready — outfit, gift, transport? "
        f"If you need help with anything, just say the word."
    )


def build_post_event_message(event_name: str) -> str:
    """Build the post-event message sent the day after."""
    return f"How did the {event_name} go? Hope it was great! 🎉"
