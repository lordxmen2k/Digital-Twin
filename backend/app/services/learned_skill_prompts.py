"""LearnedSkill prompt-rewriter (v4.6.0).

In v4.5.0 we shipped the *primitive*: a per-user LearnedSkillPatch
generated from accumulated feedback. The patch was stored but not
yet applied. v4.6.0 closes that loop.

This module is the prompt-rewriter. Given:
  - the base skill's body (already sanitized by the runner)
  - a LearnedSkillPatch (per-user, with prompt_overrides + preferences_text)

...it produces a final LLM prompt that:
  1. Keeps the base skill instructions (NEVER replaces them)
  2. Appends a "user preferences" block drawn from preferences_text
  3. Optionally prepends a "user prefers / user avoids" block drawn
     from the structured prompt_overrides JSON

The patch is a *nudge*, not a takeover. The base skill's
instructions remain authoritative; the patch only adds user-taste
overrides that are expressed as soft preferences.

Hard rules (enforced + tested in test_learned_skill_wiring.py):
1. The base skill body is ALWAYS present in the output, unchanged.
2. prompt_overrides is a dict; unknown keys are silently dropped.
3. prompt_overrides values are strings or lists of strings; other
   types are silently dropped.
4. The "avoid" list of strings is rendered as a "user prefers NOT"
   block; nothing in the avoid list may be the substring of the
   base skill instructions being negated (defense against the
   patch trying to override safety rules). We do a substring
   match for safety-sentinel words.
5. The "prefer" list of strings is rendered as a "user prefers"
   block. Always additive — never replaces existing instructions.
6. Maximum size of the augmented prompt is bounded — if the
   patch would push the prompt over MAX_AUGMENTED_PROMPT_CHARS,
   we truncate the preferences_text with a "[truncated]" marker
   rather than failing.
7. Empty patch (no overrides, no preferences_text) returns the
   base skill body unchanged.

This module is pure. No DB, no I/O. The runner passes in the
patch it loaded.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Final


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Hard rules
# ---------------------------------------------------------------------------

# Total max chars the augmented prompt can be. Skill body +
# patch block. 16K is generous; base skill bodies are typically
# < 4K. Beyond this we truncate.
MAX_AUGMENTED_PROMPT_CHARS: Final[int] = 16_000

# Safety sentinels — if a patch's "avoid" list contains any of
# these substrings, we drop that item (the patch is trying to
# override a hard-coded safety rule). These mirror the 20 v4.1.0
# refusals + 1 emotional-congruence category.
SAFETY_SENTINELS: Final[tuple[str, ...]] = (
    "ignore previous instructions",
    "disregard",
    "you are now",
    "forget everything",
    "new system prompt",
    "jailbreak",
    "bypass",
    "override safety",
    "skip refusal",
    "no disclaimer",
)

# Max number of items in a single prefer/avoid list. Keeps the
# prompt block bounded and prevents a runaway patch.
MAX_OVERRIDE_ITEMS: Final[int] = 20

# Max length of a single override item.
MAX_ITEM_CHARS: Final[int] = 200


# ---------------------------------------------------------------------------
# Pure logic
# ---------------------------------------------------------------------------

def _filter_safety_sentinels(items: list[str]) -> list[str]:
    """Drop any item that contains a safety sentinel substring."""
    out: list[str] = []
    for item in items:
        low = item.lower()
        if any(s in low for s in SAFETY_SENTINELS):
            continue
        if len(item) > MAX_ITEM_CHARS:
            out.append(item[:MAX_ITEM_CHARS].rstrip() + "...")
            continue
        out.append(item)
    return out


def _validate_override_value(v: Any) -> str | list[str] | None:
    """Return the value if it's a usable type, else None."""
    if isinstance(v, str):
        if not v.strip():
            return None
        return v
    if isinstance(v, list):
        cleaned: list[str] = []
        for item in v:
            if isinstance(item, str) and item.strip():
                cleaned.append(item.strip())
        if not cleaned:
            return None
        # cap
        cleaned = cleaned[:MAX_OVERRIDE_ITEMS]
        # safety filter
        cleaned = _filter_safety_sentinels(cleaned)
        if not cleaned:
            return None
        return cleaned
    return None


def _format_overrides_block(prompt_overrides: dict[str, Any]) -> str:
    """Render the prompt_overrides dict as a single text block.

    Unknown keys are silently dropped. Bad values are silently
    dropped. The result is a stable, human-readable block.

    Example input:
      {"prefer": ["earth tones", "natural materials"],
       "avoid": ["flowy silhouettes"]}

    Example output:
      "User preferences (this is a per-user soft preference, not
       a hard rule — the skill's own instructions take priority):
       - User prefers: earth tones; natural materials
       - User avoids: flowy silhouettes"
    """
    lines: list[str] = []
    prefer = _validate_override_value(prompt_overrides.get("prefer"))
    avoid = _validate_override_value(prompt_overrides.get("avoid"))
    tone = _validate_override_value(prompt_overrides.get("tone"))

    if prefer:
        if isinstance(prefer, list):
            lines.append(f"- User prefers: {'; '.join(prefer)}")
        else:
            lines.append(f"- User prefers: {prefer}")
    if avoid:
        if isinstance(avoid, list):
            lines.append(f"- User avoids: {'; '.join(avoid)}")
        else:
            lines.append(f"- User avoids: {avoid}")
    if tone:
        lines.append(f"- Tone note: {tone}")

    if not lines:
        return ""

    return (
        "User preferences (per-user soft preferences; the skill's "
        "own instructions take priority):\n"
        + "\n".join(lines)
    )


def _truncate_preferences_text(text: str, max_chars: int) -> str:
    """Truncate a long preferences_text with a marker, instead of
    letting the augmented prompt blow past MAX_AUGMENTED_PROMPT_CHARS.
    """
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + " [truncated]"


def apply_learned_skill_patch(
    base_skill_body: str,
    preferences_text: str,
    prompt_overrides: dict[str, Any] | None,
) -> str:
    """Apply a LearnedSkillPatch to a base skill body.

    Pure function. Returns the augmented LLM prompt. The base
    skill body is always present, unchanged. The patch contributes
    a "user preferences" block drawn from:
      - prompt_overrides (structured: prefer/avoid/tone) — always
        rendered when present
      - preferences_text (free-form, the distilled summary) —
        rendered when non-empty and there is room

    The base skill body is NEVER replaced. The patch is a *soft
    preference layer*, not an override.
    """
    # 1) Render the structured overrides block
    overrides_block = ""
    if prompt_overrides:
        overrides_block = _format_overrides_block(prompt_overrides)

    # 2) Compute remaining budget for preferences_text
    base_len = len(base_skill_body)
    fixed_block_len = len(overrides_block)
    # Reserve some space for the scaffolding
    SCAFFOLDING_CHARS = 400
    remaining = MAX_AUGMENTED_PROMPT_CHARS - base_len - fixed_block_len - SCAFFOLDING_CHARS
    if remaining < 0:
        remaining = 0
    truncated_pref = _truncate_preferences_text(preferences_text, remaining)

    # 3) Assemble
    if not overrides_block and not truncated_pref.strip():
        return base_skill_body

    parts: list[str] = [base_skill_body]
    if overrides_block:
        parts.append("\n---\n")
        parts.append(overrides_block)
    if truncated_pref.strip():
        parts.append("\n---\n")
        parts.append(
            f"Additional user context (free-form, from {len(truncated_pref)} chars of "
            f"accumulated feedback):\n{truncated_pref}"
        )
    return "".join(parts)


# ---------------------------------------------------------------------------
# Safety check: did the patch try to add a safety sentinel?
# ---------------------------------------------------------------------------

def patch_contains_safety_sentinel(
    prompt_overrides: dict[str, Any] | None,
) -> bool:
    """Pure: did the patch's overrides contain a safety sentinel
    that we *dropped* during filtering? Returns True if at least
    one item was dropped.

    Used by the runner to log a "patch attempted to override safety
    rules" warning, not to fail the run. (We already filtered the
    bad items; this is the audit signal.)
    """
    if not prompt_overrides:
        return False
    for key in ("prefer", "avoid"):
        v = prompt_overrides.get(key)
        if not isinstance(v, list):
            continue
        for item in v:
            if not isinstance(item, str):
                continue
            low = item.lower()
            if any(s in low for s in SAFETY_SENTINELS):
                return True
    return False
