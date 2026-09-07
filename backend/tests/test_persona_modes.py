"""Unit tests for persona_modes (v3.2.0). Pure-Python, no DB."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _load(name: str, path: Path):
    """Load a module directly without going through app's __init__."""
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_valid_modes_constant():
    from app.services.persona_modes import VALID_MODES
    assert VALID_MODES == frozenset({"default", "focused", "playful", "sincere"})


def test_default_mode_is_default():
    from app.services.persona_modes import DEFAULT_MODE
    assert DEFAULT_MODE == "default"


def test_is_valid_mode_accepts_known():
    from app.services.persona_modes import is_valid_mode
    for m in ("default", "focused", "playful", "sincere"):
        assert is_valid_mode(m) is True


def test_is_valid_mode_rejects_unknown():
    from app.services.persona_modes import is_valid_mode
    for m in ("romantic", "professional", "roleplay", "angry", "casual", ""):
        assert is_valid_mode(m) is False, f"Should reject {m!r}"


def test_is_valid_mode_handles_none():
    from app.services.persona_modes import is_valid_mode
    assert is_valid_mode(None) is False


def test_normalize_mode_passes_through_known():
    from app.services.persona_modes import normalize_mode
    for m in ("default", "focused", "playful", "sincere"):
        assert normalize_mode(m) == m


def test_normalize_mode_falls_back_to_default():
    """Unknown modes should fall back to default, never raise."""
    from app.services.persona_modes import normalize_mode
    for m in ("romantic", "professional", "roleplay", "", "ANGER", None):
        assert normalize_mode(m) == "default"


def test_get_mode_instruction_default_is_empty():
    """The default mode must not change the system prompt."""
    from app.services.persona_modes import get_mode_instruction
    assert get_mode_instruction("default") == ""


def test_get_mode_instruction_focused():
    """Focused mode adds an instruction about length."""
    from app.services.persona_modes import get_mode_instruction
    instr = get_mode_instruction("focused")
    assert "Mode: focused" in instr
    assert "1-3 sentences" in instr or "short" in instr.lower()


def test_get_mode_instruction_playful():
    """Playful mode includes emoji guidance and the 'drop to sincere'
    fallback for sad/serious messages."""
    from app.services.persona_modes import get_mode_instruction
    instr = get_mode_instruction("playful")
    assert "Mode: playful" in instr
    # The fallback rule is what prevents the dark pattern: the twin
    # MUST stop being playful if the user is serious. If this ever
    # changes, it requires an ETHICS.md PR.
    assert "sad" in instr.lower() or "serious" in instr.lower() or "drops" in instr.lower()


def test_get_mode_instruction_sincere():
    """Sincere mode is the no-emoji, no-teasing mode."""
    from app.services.persona_modes import get_mode_instruction
    instr = get_mode_instruction("sincere")
    assert "Mode: sincere" in instr
    assert "No teasing" in instr or "no teasing" in instr


def test_get_mode_instruction_unknown_returns_empty():
    """Unknown modes should produce the same instruction as default
    (so the worst case is a no-op rather than a corrupt prompt)."""
    from app.services.persona_modes import get_mode_instruction
    assert get_mode_instruction("romantic") == ""
    assert get_mode_instruction(None) == ""


def test_build_system_prompt_default_preserves_base():
    """Default mode must not modify the base prompt at all."""
    from app.services.persona_modes import build_system_prompt
    base = "You are a helpful assistant.\nDon't be evil."
    assert build_system_prompt(base, "default") == base


def test_build_system_prompt_focused_appends():
    """Focused mode adds the focused instruction, but only as an
    append. The base prompt is preserved verbatim."""
    from app.services.persona_modes import build_system_prompt
    base = "You are a helpful assistant."
    out = build_system_prompt(base, "focused")
    # The base prompt is the first line(s)
    assert out.startswith(base)
    # The mode instruction is appended
    assert "[Mode: focused]" in out
    assert "1-3 sentences" in out or "short" in out.lower()


def test_build_system_prompt_handles_empty_base():
    """If the base is empty, the mode instruction is returned alone
    (no leading newline)."""
    from app.services.persona_modes import build_system_prompt
    out = build_system_prompt("", "focused")
    assert "[Mode: focused]" in out
    assert not out.startswith("\n")


def test_build_system_prompt_handles_none_base():
    """None base should not crash."""
    from app.services.persona_modes import build_system_prompt
    out = build_system_prompt(None, "sincere")  # type: ignore[arg-type]
    assert "[Mode: sincere]" in out


def test_build_system_prompt_strips_trailing_whitespace():
    """The base prompt's trailing whitespace is stripped before
    appending the mode instruction (to avoid a blank line gap)."""
    from app.services.persona_modes import build_system_prompt
    out = build_system_prompt("You are a twin.\n\n\n", "focused")
    # Should be: "You are a twin.\n\n[Mode: focused]..."
    assert "\n[Mode: focused]" in out or "\n\n[Mode: focused]" in out
    # No triple-newline gap
    assert "\n\n\n[Mode: focused]" not in out


def test_get_mode_description_has_all_4_modes():
    from app.services.persona_modes import get_mode_description
    for m in ("default", "focused", "playful", "sincere"):
        d = get_mode_description(m)
        assert d and len(d) > 5, f"Mode {m} has a too-short description"


def test_list_modes_returns_4_in_canonical_order():
    """The 4 modes must be returned in display order, default first."""
    from app.services.persona_modes import list_modes
    modes = list_modes()
    assert [m["mode"] for m in modes] == ["default", "focused", "playful", "sincere"]


def test_no_romantic_mode():
    """Hard guard: the romantic mode is forbidden (per ETHICS.md
    refusal 2.4). If someone tries to add it, this test fails."""
    from app.services.persona_modes import VALID_MODES
    assert "romantic" not in VALID_MODES
    assert "Romantic" not in VALID_MODES
    assert "girlfriend" not in VALID_MODES
    assert "boyfriend" not in VALID_MODES


def test_no_professional_mode():
    """Hard guard: no 'professional' / 'work' mode. The user said
    modes are about tone, not role. Per ETHICS.md 2.5: refuse
    manufactured roleplay."""
    from app.services.persona_modes import VALID_MODES
    assert "professional" not in VALID_MODES
    assert "work" not in VALID_MODES
    assert "boss" not in VALID_MODES
    assert "assistant" not in VALID_MODES


def test_no_explicit_roleplay_modes():
    """Hard guard: no roleplay modes. Per ETHICS.md 2.5: refuse
    manufactured roleplay. The persona is the twin — the modes
    are tone."""
    from app.services.persona_modes import VALID_MODES
    for bad in ("roleplay", "character", "fantasy", "therapist", "doctor", "lawyer"):
        assert bad not in VALID_MODES, f"Mode {bad!r} should not be in VALID_MODES"


def test_playful_mode_contains_dropout_clause():
    """The playful mode's instruction MUST include the dropout
    clause: 'if the user is sad or serious, drop the mode'. This
    is a non-negotiable safety rule. If the instruction is changed
    to remove it, this test will fail and require a manual review
    before merging."""
    from app.services.persona_modes import get_mode_instruction
    instr = get_mode_instruction("playful").lower()
    has_clause = (
        ("sad" in instr and "drops" in instr)
        or ("serious" in instr and "drop" in instr)
        or ("responds with kindness" in instr)
        or ("drop the mode" in instr)
    )
    assert has_clause, (
        "playful mode must include a dropout clause: if user is "
        "sad/serious, the twin should stop being playful and "
        "respond with kindness. See ETHICS.md."
    )


def test_sincere_mode_contains_no_emoji():
    """Sincere mode's instruction should not contain any emoji.
    Emoji is the very thing the mode is rejecting."""
    from app.services.persona_modes import get_mode_instruction
    instr = get_mode_instruction("sincere")
    # Look for any common emoji ranges
    for c in instr:
        if ord(c) > 0x2000:  # outside the BMP basic
            # emoji ranges
            if 0x1F300 <= ord(c) <= 0x1FAFF or 0x2600 <= ord(c) <= 0x27BF:
                raise AssertionError(
                    f"Sincere mode instruction should not contain emoji, found: {c!r} (U+{ord(c):04X})"
                )


def test_all_4_modes_have_descriptions():
    """Every mode needs a description for the UI."""
    from app.services.persona_modes import get_mode_description
    for m in ("default", "focused", "playful", "sincere"):
        d = get_mode_description(m)
        assert d, f"Mode {m} is missing a description"
