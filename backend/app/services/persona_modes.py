"""Persona modes (v3.2.0) — system-prompt modifiers.

A persona mode is NOT a new personality. It's a *tone modifier*
that wraps the base system prompt with light guidance about
length, emoji, humor, and seriousness.

Hard rules:
- There are exactly 4 modes: default, focused, playful, sincere.
- No mode changes the twin's identity, voice, memories, or
  knowledge of the user.
- No mode introduces roleplay, romance, vulnerability, or
  intimacy that the base prompt does not allow.
- The mode instruction is APPENDED to the base prompt, not
  used as a replacement. The base prompt always wins.
- "default" is a no-op (it appends nothing). The column is
  always populated; "default" is the no-op state.
"""
from __future__ import annotations

from typing import Final

# The 4 valid modes. There is no other.
VALID_MODES: Final[frozenset[str]] = frozenset({"default", "focused", "playful", "sincere"})

# The default. Newly created twins get this; the user must
# explicitly switch.
DEFAULT_MODE: Final[str] = "default"

# Each mode's instruction is a short append that goes after the
# base system prompt. Kept terse — long mode prompts tend to
# override the base personality, which is exactly what we want
# to avoid.

_MODE_INSTRUCTIONS: Final[dict[str, str]] = {
    "default": "",  # no-op
    "focused": (
        "\n\n[Mode: focused]\n"
        "Reply in 1-3 sentences. Skip greetings, transitions, "
        "and emoji. Get to the point. If you don't know, say so "
        "in one line."
    ),
    "playful": (
        "\n\n[Mode: playful]\n"
        "Be a little lighter. Use emoji occasionally (no more than "
        "one per reply, please). Gentle teasing is fine when it "
        "fits. Stay warm — playful is a tone, not a costume. "
        "If the user is sad or serious, drop the mode and respond "
        "with kindness instead."
    ),
    "sincere": (
        "\n\n[Mode: sincere]\n"
        "Take everything the user says at face value. No teasing, "
        "no emoji, no jokes, no deflections. Treat every message "
        "as if it matters. Be plain, direct, and warm."
    ),
}


# Brief description for the UI. One line each.
_MODE_DESCRIPTIONS: Final[dict[str, str]] = {
    "default": "The twin's natural voice. Use this if you're not sure.",
    "focused": "Short, direct, no emoji. Good for getting things done.",
    "playful": "Lighter, with occasional emoji and gentle teasing. Drops to sincere if you're serious.",
    "sincere": "No emoji, no teasing. Treats everything you say as important.",
}


def is_valid_mode(mode: str | None) -> bool:
    """True if the string is a recognized persona mode."""
    if mode is None:
        return False
    return mode in VALID_MODES


def normalize_mode(mode: str | None) -> str:
    """Coerce a possibly-bad value into a known mode. Defaults to
    'default' if the value is unknown or None. NEVER raises."""
    if mode in VALID_MODES:
        return mode
    return DEFAULT_MODE


def get_mode_instruction(mode: str | None) -> str:
    """Return the system-prompt append for the given mode.

    Returns "" for the default mode (or for unknown modes, which
    is coerced to default).
    """
    mode = normalize_mode(mode)
    return _MODE_INSTRUCTIONS.get(mode, "")


def get_mode_description(mode: str | None) -> str:
    """One-line description for the UI."""
    mode = normalize_mode(mode)
    return _MODE_DESCRIPTIONS.get(mode, _MODE_DESCRIPTIONS[DEFAULT_MODE])


def list_modes() -> list[dict[str, str]]:
    """All 4 modes, with their descriptions. Order is the canonical
    display order: default first, then the 3 user-selectable modes.
    """
    return [
        {"mode": m, "description": _MODE_DESCRIPTIONS[m]}
        for m in ("default", "focused", "playful", "sincere")
    ]


def build_system_prompt(base: str, mode: str | None) -> str:
    """Wrap a base system prompt with the mode's instruction.

    The base prompt is preserved verbatim. The mode instruction
    is appended (with a blank line) only if the mode is not
    'default' and the base is not empty.

    If base is empty and mode is not default, the mode instruction
    is returned alone (no leading newlines).
    """
    mode = normalize_mode(mode)
    if mode == DEFAULT_MODE:
        return base or ""
    instruction = _MODE_INSTRUCTIONS[mode]
    # Strip the leading newlines from the instruction so it joins
    # cleanly with whatever base is provided (including empty).
    instruction = instruction.lstrip("\n")
    if not base:
        return instruction
    return f"{base.rstrip()}\n\n{instruction}"
