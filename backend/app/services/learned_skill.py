"""LearnedSkill primitive (v4.5.0).

A LearnedSkill is a per-user variant of a base skill, generated
automatically from the user's accumulated feedback. The flow:

  base skill (e.g. event-outfit)
  + user's stored feedback (e.g. 3x "I prefer earth tones")
  + accumulated clarifications
  = per-user LearnedSkill variant

The variant adjusts the LLM prompt to reflect the user's taste.
Over time, the skill gets better at producing output the user
likes — without the user having to write a single config.

Hard rules (enforced + tested in test_learned_skill.py):
1. LEARNED_SKILL_MIN_FEEDBACK = 3 (need 3+ feedback events to generate)
2. LEARNED_SKILL_FEEDBACK_WINDOW_DAYS = 30
3. LEARNED_SKILL_MAX_PER_USER = 10  # hard cap on per-user variants
4. LEARNED_SKILL_LRU_FALLBACK_DAYS = 90  # variants older than this get pruned
5. The base skill is NEVER modified. The LearnedSkill is a
   per-user patch, stored separately.
6. The LLM-judge generation of the patch costs $0.05 max.
7. The user can disable LearnedSkill for any skill via the
   per-skill preference (defaults to enabled).
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Final


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Hard rules
# ---------------------------------------------------------------------------

LEARNED_SKILL_MIN_FEEDBACK: Final[int] = 3
LEARNED_SKILL_FEEDBACK_WINDOW_DAYS: Final[int] = 30
LEARNED_SKILL_MAX_PER_USER: Final[int] = 10
LEARNED_SKILL_LRU_FALLBACK_DAYS: Final[int] = 90
LEARNED_SKILL_PROMPT_GENERATION_COST_MAX_USD: Final[float] = 0.05


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SkillFeedback:
    """A single piece of user feedback on a skill invocation."""
    feedback_id: uuid.UUID
    user_id: uuid.UUID
    skill_id: str
    feedback_type: str  # 'positive' | 'negative' | 'clarification' | 'abandon'
    feedback_text: str | None
    created_at: datetime


@dataclass(frozen=True)
class LearnedSkillPatch:
    """The per-user patch that augments a base skill's LLM prompt."""
    patch_id: uuid.UUID
    user_id: uuid.UUID
    base_skill_id: str
    # The raw preferences distilled from feedback, e.g.
    # "user prefers earth tones over jewel tones; user dislikes
    #  flowy silhouettes; user always wants 3 options ranked by
    #  weather-appropriateness."
    preferences_text: str
    # The number of feedback events that generated this patch
    evidence_count: int
    # When the patch was generated (and when it should be re-checked)
    generated_at: datetime
    last_refreshed_at: datetime
    # The base skill version this patch was generated against
    base_skill_version: str
    # v4.6.0: structured prompt-rewriter overrides. The
    # prompt-rewriter reads this to render a "user prefers /
    # user avoids / tone" block at LLM-invocation time. Optional;
    # older patches (generated before v4.6.0) won't have it.
    # The expected shape is:
    #   {
    #     "prefer": list[str] | str,   # user-taste positives
    #     "avoid":  list[str] | str,   # user-taste negatives
    #     "tone":   str,               # soft tone direction
    #   }
    # Unknown keys are silently dropped by the rewriter.
    prompt_overrides: dict[str, Any] | None = None


@dataclass(frozen=True)
class LearnedSkillEligibility:
    """Whether a base skill is eligible for a LearnedSkill patch
    for a given user."""
    is_eligible: bool
    reason: str
    recent_feedback_count: int
    proposal: LearnedSkillPatch | None = None


# ---------------------------------------------------------------------------
# Pure logic
# ---------------------------------------------------------------------------

def count_recent_feedback(
    feedback_history: list[SkillFeedback],
    now: datetime | None = None,
    window_days: int = LEARNED_SKILL_FEEDBACK_WINDOW_DAYS,
) -> int:
    """Pure: count how many feedback events fall in the last
    `window_days`."""
    if now is None:
        now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)
    return sum(1 for f in feedback_history if f.created_at >= cutoff)


def is_skill_eligible_for_learned(
    feedback_history: list[SkillFeedback],
    base_skill_id: str,
    now: datetime | None = None,
) -> LearnedSkillEligibility:
    """Pure: decide whether a base skill is eligible for a
    LearnedSkill patch for the user.

    The skill is eligible if:
    - There are >= MIN_FEEDBACK recent feedback events for this
      skill (across all feedback types — positive counts too,
      because it tells us what they liked)
    - The user hasn't disabled LearnedSkill for this skill
      (assumed false; per-skill pref in the user_skill_preferences
      table)
    """
    if now is None:
        now = datetime.now(timezone.utc)
    skill_feedback = [f for f in feedback_history if f.skill_id == base_skill_id]
    recent_count = count_recent_feedback(skill_feedback, now=now)
    if recent_count < LEARNED_SKILL_MIN_FEEDBACK:
        return LearnedSkillEligibility(
            is_eligible=False,
            reason=f"only {recent_count} feedback events; need >= {LEARNED_SKILL_MIN_FEEDBACK}",
            recent_feedback_count=recent_count,
            proposal=None,
        )
    return LearnedSkillEligibility(
        is_eligible=True,
        reason=f"{recent_count} recent feedback events",
        recent_feedback_count=recent_count,
        proposal=None,  # Caller generates the actual patch via LLM
    )


def is_patch_stale(
    patch: LearnedSkillPatch,
    now: datetime | None = None,
    max_age_days: int = LEARNED_SKILL_LRU_FALLBACK_DAYS,
) -> bool:
    """Pure: is this patch too old to be used? Returns True if the
    last refresh was more than `max_age_days` ago."""
    if now is None:
        now = datetime.now(timezone.utc)
    return (now - patch.last_refreshed_at).days > max_age_days


def build_augmented_prompt(
    base_skill_body: str,
    patch: LearnedSkillPatch,
) -> str:
    """Pure: combine a base skill's body with a user's patch.

    The result is the LLM prompt for a skill invocation: the base
    skill's instructions, followed by a "user preferences" block.

    Per-user block is small and focused on ACTIONABLE preferences
    (e.g. "user prefers earth tones"), not vague impressions.
    """
    return (
        f"{base_skill_body}\n\n"
        f"---\n\n"
        f"## User preferences (learned from {patch.evidence_count} past "
        f"interactions, last refreshed {patch.last_refreshed_at.strftime('%Y-%m-%d')}):\n\n"
        f"{patch.preferences_text}\n"
    )


def should_refresh_patch(
    patch: LearnedSkillPatch,
    new_feedback_count: int,
    now: datetime | None = None,
) -> bool:
    """Pure: should we re-generate this patch?

    Re-generate if:
    - The patch is stale (>max_age_days since last refresh)
    - The user has >= 3 new feedback events since the patch was
      last refreshed (so there's meaningful new signal)
    """
    if is_patch_stale(patch, now=now):
        return True
    return new_feedback_count >= LEARNED_SKILL_MIN_FEEDBACK


def can_user_have_more_patches(
    existing_patch_count: int,
) -> bool:
    """Pure: is the user under the per-user cap for LearnedSkill
    patches?"""
    return existing_patch_count < LEARNED_SKILL_MAX_PER_USER
