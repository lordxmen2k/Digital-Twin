"""SkillEvaluator (v4.2.0) - the always-on learning loop.

The user wants the twin to:
1. ALWAYS evaluate user requests - even when no skill exists, ask
   'could this become a skill?' and accumulate a signal.
2. ALWAYS evaluate user feedback on skill output - if they said
   'this is wrong' or sent a thumbs-down, ask them to clarify, then
   propose a skill update.

This module runs on every user turn (after the chat orchestrator and
any skill finish) and decides whether to:
- Emit a SkillGapSignal (the user is asking for something we don't have)
- Emit a SkillFeedback (the user is dissatisfied with a skill)
- Generate a SkillProposal (after enough signal)

Hard rules (enforced + tested in test_skill_evaluator.py):
1. GAP_SIGNAL_THRESHOLD = 3 - 3+ similar requests in 30 days -> proposal
2. GAP_SIGNAL_WINDOW_DAYS = 30
3. PROPOSAL_MAX_PER_USER_PER_MONTH = 3
4. PROPOSAL_REQUIRED_EDIT = True - always show the diff before accepting
5. EVALUATOR_OVERHEAD_MS = 50 - target overhead per turn
6. The twin NEVER auto-creates a skill. It only PROPOSES.
7. The twin NEVER auto-updates an existing skill. It only PROPOSES.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Final

from app.services.skill_loader import (
    RegisteredSkill,
    SKILL_REGISTRY,
    all_skills,
)


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Hard rules (constants; tests pin these)
# ---------------------------------------------------------------------------

GAP_SIGNAL_THRESHOLD: Final[int] = 3
GAP_SIGNAL_WINDOW_DAYS: Final[int] = 30
PROPOSAL_MAX_PER_USER_PER_MONTH: Final[int] = 3
PROPOSAL_REQUIRED_EDIT: Final[bool] = True
EVALUATOR_OVERHEAD_MS: Final[int] = 50

# Explicit feedback trigger phrases (case-insensitive substring match)
EXPLICIT_NEGATIVE_PHRASES: Final[tuple[str, ...]] = (
    "this is wrong",
    "this isn't right",
    "this isn't what i asked",
    "this is not what i asked",
    "no, do it differently",
    "that's not what i wanted",
    "that's wrong",
    "wrong answer",
    "bad answer",
    "not helpful",
    "thumbs down",
    "👎",
)

EXPLICIT_POSITIVE_PHRASES: Final[tuple[str, ...]] = (
    "thanks!",
    "thank you!",
    "perfect",
    "exactly what i asked",
    "exactly what i wanted",
    "great job",
    "well done",
    "👍",
    "thumbs up",
)


# ---------------------------------------------------------------------------
# Pure detection functions (no I/O)
# ---------------------------------------------------------------------------

def is_explicit_negative_feedback(user_message: str) -> bool:
    """Return True iff the user message contains an explicit negative
    feedback phrase. The 2-turn re-ask heuristic is separate
    (handled in detect_implicit_reask)."""
    lower = user_message.lower()
    return any(phrase in lower for phrase in EXPLICIT_NEGATIVE_PHRASES)


def is_explicit_positive_feedback(user_message: str) -> bool:
    """Return True iff the user message contains an explicit positive
    feedback phrase."""
    lower = user_message.lower()
    return any(phrase in lower for phrase in EXPLICIT_POSITIVE_PHRASES)


def is_2turn_reask(
    user_message: str,
    last_user_message: str | None,
    similarity_threshold: float = 0.50,
    embed_fn=None,
) -> bool:
    """Return True iff the user's current message is a re-ask of their
    previous message (within the same session).

    The 2-turn re-ask is a conservative implicit signal: the user
    re-asking for the same thing within 2 turns suggests the
    previous response wasn't quite right.

    For v4.2.0 we use a simple keyword overlap as a stand-in for
    semantic similarity (no LLM call). The threshold is tunable.
    """
    if last_user_message is None:
        return False
    if embed_fn is not None:
        # Real semantic similarity (optional)
        a = embed_fn(user_message)
        b = embed_fn(last_user_message)
        # Simple cosine
        n = min(len(a), len(b))
        if n == 0:
            return False
        dot = sum(a[i] * b[i] for i in range(n))
        na = sum(x * x for x in a) ** 0.5
        nb = sum(x * x for x in b) ** 0.5
        if na == 0 or nb == 0:
            return False
        return (dot / (na * nb)) >= similarity_threshold

    # Fallback: keyword overlap (Jaccard)
    def _tokens(s: str) -> set[str]:
        return set(re.findall(r"\b\w+\b", s.lower()))

    a = _tokens(user_message)
    b = _tokens(last_user_message)
    if not a or not b:
        return False
    intersection = a & b
    union = a | b
    return (len(intersection) / len(union)) >= similarity_threshold


# ---------------------------------------------------------------------------
# Gap signal detection
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class GapSignalDecision:
    """The evaluator's decision about a user turn + its gap-signal status."""
    should_record_gap_signal: bool
    proposed_topic: str
    reasoning: str


def decide_gap_signal(
    user_message: str,
    matched_skill_id: str | None,
    last_user_message: str | None = None,
) -> GapSignalDecision:
    """Decide whether the user's message is a "no skill handles this"
    gap signal.

    Returns:
    - should_record_gap_signal: True iff the user message did NOT
      match any skill and is a substantive request (not just chitchat)
    - proposed_topic: a short slug derived from the message (e.g.
      "logo-design" from "can you help me design a logo for my bakery")
    - reasoning: the LLM-style reasoning (or the heuristic-derived
      reason in v4.2.0)

    For v4.2.0 we use a heuristic: if the message is >= 8 words,
    doesn't match a skill, and contains a "request" verb (help, make,
    create, design, find, research, suggest, recommend, build, write),
    it's a gap signal. v5.x can swap in an LLM-judge.
    """
    if matched_skill_id is not None:
        return GapSignalDecision(
            should_record_gap_signal=False,
            proposed_topic="",
            reasoning="matched_skill",
        )
    # Strip and check
    stripped = user_message.strip()
    if len(stripped.split()) < 8:
        return GapSignalDecision(
            should_record_gap_signal=False,
            proposed_topic="",
            reasoning="too_short",
        )
    REQUEST_VERBS = {
        "help", "make", "create", "design", "find", "research",
        "suggest", "recommend", "build", "write", "plan", "organize",
        "schedule", "calculate", "analyze", "summarize", "draft",
        "review", "translate", "explain", "teach", "show", "list",
    }
    lower = stripped.lower()
    has_request_verb = any(verb in lower.split() for verb in REQUEST_VERBS)
    if not has_request_verb:
        return GapSignalDecision(
            should_record_gap_signal=False,
            proposed_topic="",
            reasoning="no_request_verb",
        )
    # Derive a topic slug from the first 2-3 meaningful words
    words = [w for w in re.findall(r"\b[a-z]+\b", lower)
             if w not in {"can", "you", "please", "the", "a", "an", "for", "me", "i", "to", "my", "in", "on", "of"}]
    topic = "-".join(words[:3]) if words else "general-request"
    if not topic:
        topic = "general-request"
    return GapSignalDecision(
        should_record_gap_signal=True,
        proposed_topic=topic,
        reasoning=f"no skill matches, {len(stripped.split())} words, has request verb",
    )


def should_generate_proposal(
    gap_signals_for_user_topic: list[datetime],
    proposals_this_month: int,
) -> bool:
    """Decide whether a SkillProposal should be generated.

    Hard rules:
    - GAP_SIGNAL_THRESHOLD (3) signals in the last GAP_SIGNAL_WINDOW_DAYS
      (30 days) for the same (user, topic) pair
    - PROPOSAL_MAX_PER_USER_PER_MONTH (3) not yet reached
    """
    if proposals_this_month >= PROPOSAL_MAX_PER_USER_PER_MONTH:
        return False
    cutoff = datetime.now(timezone.utc) - timedelta(days=GAP_SIGNAL_WINDOW_DAYS)
    recent = [t for t in gap_signals_for_user_topic if t >= cutoff]
    return len(recent) >= GAP_SIGNAL_THRESHOLD


# ---------------------------------------------------------------------------
# Skill update proposals (from feedback, not from gap signals)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SkillUpdateDecision:
    """Should we propose an update to an existing skill based on
    user feedback?"""
    should_propose_update: bool
    target_skill_id: str
    rationale: str


def should_propose_skill_update(
    skill_id: str,
    feedback_count_last_30d: int,
    proposals_this_month: int,
) -> SkillUpdateDecision:
    """Decide whether to propose an update to an existing skill.

    Hard rule: 1+ clarification feedback OR 2+ negative feedback
    (👎) on the same skill in 30 days.

    For v4.2.0 we use the simpler rule: 1+ negative feedback in 30
    days triggers a proposal. v5.x can use the more complex
    1-clarification-OR-2-downvotes rule.
    """
    if proposals_this_month >= PROPOSAL_MAX_PER_USER_PER_MONTH:
        return SkillUpdateDecision(
            should_propose_update=False,
            target_skill_id=skill_id,
            rationale="proposal_quota_reached",
        )
    if feedback_count_last_30d >= 1:
        return SkillUpdateDecision(
            should_propose_update=True,
            target_skill_id=skill_id,
            rationale=f"{feedback_count_last_30d} negative feedback events in last 30 days",
        )
    return SkillUpdateDecision(
        should_propose_update=False,
        target_skill_id=skill_id,
        rationale="insufficient_feedback",
    )


# ---------------------------------------------------------------------------
# The full per-turn evaluation
# ---------------------------------------------------------------------------

@dataclass
class EvaluationResult:
    """The SkillEvaluator's output for a single user turn."""
    gap_signal: GapSignalDecision | None
    feedback_type: str | None  # 'positive' | 'negative' | 'clarification' | 'abandon' | None
    feedback_skill_id: str | None
    proposal_to_generate: str | None  # 'new' or 'update' or None
    proposal_target_skill_id: str | None
    proposal_rationale: str | None


def evaluate_turn(
    user_message: str,
    matched_skill_id: str | None,
    last_skill_invocation_id: str | None = None,
    last_user_message: str | None = None,
) -> EvaluationResult:
    """The single per-turn evaluation function. Pure: takes inputs,
    returns a decision. The DB I/O for persisting the result lives
    in services/skill_evaluator_persist.py (or is inlined in the
    chat orchestrator's wiring).

    The function:
    1. Detects explicit positive/negative feedback
    2. Detects 2-turn re-ask (implicit negative signal)
    3. Decides whether to record a gap signal
    4. (Caller checks thresholds to decide whether to generate proposals)
    """
    # Step 1: explicit feedback
    feedback_type: str | None = None
    if is_explicit_negative_feedback(user_message):
        feedback_type = "negative"
    elif is_explicit_positive_feedback(user_message):
        feedback_type = "positive"
    elif is_2turn_reask(user_message, last_user_message):
        feedback_type = "negative"  # Treat re-ask as implicit negative

    # Step 2: gap signal
    gap = decide_gap_signal(user_message, matched_skill_id, last_user_message)

    # Step 3: feedback_skill_id - which skill is the feedback about?
    # Negative feedback attaches to the matched skill (the one whose
    # output the user is rejecting). Positive feedback also attaches
    # to the matched skill. The 2-turn reask with no matched skill
    # (because the previous turn didn't have one) has no skill target.
    feedback_skill_id: str | None = None
    if feedback_type is not None:
        feedback_skill_id = matched_skill_id or last_skill_invocation_id

    return EvaluationResult(
        gap_signal=gap if gap.should_record_gap_signal else None,
        feedback_type=feedback_type,
        feedback_skill_id=feedback_skill_id,
        # Proposal generation requires DB queries for the thresholds;
        # the caller checks and may set these fields.
        proposal_to_generate=None,
        proposal_target_skill_id=None,
        proposal_rationale=None,
    )
