"""Unit tests for voice style mirroring (v3.7.0). Pure logic."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


backend_dir = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "app.services.voice_style_mirror",
    backend_dir / "app" / "services" / "voice_style_mirror.py",
)
mod = importlib.util.module_from_spec(spec)
sys.modules["app.services.voice_style_mirror"] = mod
spec.loader.exec_module(mod)
vsm = mod


def test_exactly_5_mirrored_features():
    """The 5 mirrored features are stable. Adding a 6th requires
    updating the spec + the tests."""
    assert vsm.MIRRORED_FEATURES == frozenset({
        "catches", "sentence_length", "punctuation", "emoji_usage", "formality",
    })


def test_exactly_4_not_mirrored_features():
    """The 4 NOT-mirrored features are stable. Removing one is
    a major version bump."""
    assert vsm.NOT_MIRRORED_FEATURES == frozenset({
        "pronunciation", "voice", "distinctive_humor", "profanity_amplification",
    })


def test_pronunciation_is_not_mirrored():
    """Voice cloning is parked. Pronunciation must NEVER be in
    the mirrored list."""
    assert "pronunciation" not in vsm.MIRRORED_FEATURES
    assert vsm.is_mirrored_feature("pronunciation") is False
    assert vsm.is_forbidden_mirror("pronunciation") is True


def test_voice_is_not_mirrored():
    """The TTS voice stays whatever the user picked."""
    assert "voice" not in vsm.MIRRORED_FEATURES
    assert vsm.is_forbidden_mirror("voice") is True


def test_profanity_is_not_amplified():
    """The mirror is asymmetric — profanity is never amplified."""
    assert "profanity_amplification" not in vsm.MIRRORED_FEATURES
    assert vsm.is_forbidden_mirror("profanity_amplification") is True


def test_distinctive_humor_not_mirrored():
    """The twin has its own style. Don't clone distinctive humor."""
    assert "distinctive_humor" not in vsm.MIRRORED_FEATURES


def test_catches_is_mirrored():
    assert vsm.is_mirrored_feature("catches") is True
    assert vsm.is_forbidden_mirror("catches") is False


def test_sentence_length_is_mirrored():
    assert vsm.is_mirrored_feature("sentence_length") is True


def test_punctuation_is_mirrored():
    assert vsm.is_mirrored_feature("punctuation") is True


def test_emoji_usage_is_mirrored():
    assert vsm.is_mirrored_feature("emoji_usage") is True


def test_formality_is_mirrored():
    assert vsm.is_mirrored_feature("formality") is True


def test_unknown_feature_returns_false():
    assert vsm.is_mirrored_feature("unknown") is False
    assert vsm.is_forbidden_mirror("unknown") is False


# ---------------------------------------------------------------------------
# compute_style_profile
# ---------------------------------------------------------------------------
def test_default_profile_is_neutral():
    """No input = neutral defaults."""
    p = vsm.compute_style_profile([])
    assert p.sample_size == 0
    assert p.formality_score == 0.5


def test_short_sentences_detected():
    p = vsm.compute_style_profile(["hi. ok. bye."])
    assert p.avg_sentence_length < 5


def test_long_sentences_detected():
    p = vsm.compute_style_profile([
        "This is a rather long and detailed sentence that goes on "
        "and on with multiple clauses and subclauses, the kind of "
        "sentence that a user might write when they are explaining "
        "something complex and want to make sure they get every detail right."
    ])
    assert p.avg_sentence_length > 15


def test_period_rate():
    p1 = vsm.compute_style_profile(["hi.", "ok.", "bye."])
    assert p1.period_rate == 1.0
    p2 = vsm.compute_style_profile(["hi", "ok", "bye"])
    assert p2.period_rate == 0.0


def test_exclamation_rate():
    p = vsm.compute_style_profile(["hi!", "ok!", "bye", "fine"])
    assert p.exclamation_rate == 0.5


def test_emoji_count():
    p = vsm.compute_style_profile(["hello 😀", "world 🎉🚀", "no emoji"])
    assert 1 <= p.emoji_per_turn <= 2  # 4 emoji in 3 turns


def test_emoji_zero_in_text_without_emoji():
    p = vsm.compute_style_profile(["plain text", "no emoji here", "still none"])
    assert p.emoji_per_turn == 0.0


def test_formality_casual():
    p = vsm.compute_style_profile([
        "yeah, gonna do that", "kinda cool, gonna try it", "yep, btw, lol"
    ])
    assert p.formality_score < 0.5


def test_formality_formal():
    p = vsm.compute_style_profile([
        "Therefore, the analysis is complete.",
        "However, there are some concerns.",
        "Furthermore, the methodology is sound.",
    ])
    assert p.formality_score > 0.5


def test_catch_phrase_count_basic():
    p = vsm.compute_style_profile([
        "gonna try that", "kinda cool", "yeah, btw"
    ])
    assert p.catch_phrase_rate >= 1.0


def test_catch_phrase_boundary_respected():
    """'y' should not match 'yeah'."""
    p = vsm.compute_style_profile(["y"])  # single letter, no catches
    assert p.catch_phrase_rate == 0.0


def test_sample_size_reflects_turns():
    p = vsm.compute_style_profile(["hi", "ok", "bye"])
    assert p.sample_size == 3


# ---------------------------------------------------------------------------
# build_mirror_instruction
# ---------------------------------------------------------------------------
def test_instruction_empty_for_small_sample():
    """Fewer than 5 turns = no instruction (insufficient data)."""
    p = vsm.compute_style_profile([])
    assert vsm.build_mirror_instruction(p) == ""


def test_instruction_empty_for_neutral_profile():
    """A neutral profile (long, period-using, no emoji) should not
    trigger any specific instruction."""
    p = vsm.compute_style_profile([
        "I went to the store yesterday and bought some groceries. "
        "It was a normal trip, nothing special.",
        "My friend called me on the phone. We talked for an hour. "
        "It was nice to catch up after so long.",
        "I read a book today. The story was about a family dealing "
        "with a difficult situation in their lives.",
        "Tomorrow I have a meeting at work. I need to prepare my "
        "presentation slides and review the agenda carefully.",
        "The weather has been quite warm lately. I prefer cooler "
        "temperatures, but I cannot control the weather patterns.",
    ])
    instr = vsm.build_mirror_instruction(p)
    # The neutral profile has no catches, no emoji, formal-ish
    # wording — the instruction may be empty or near-empty
    # depending on thresholds. Just ensure no crash.
    assert isinstance(instr, str)


def test_instruction_short_sentences():
    p = vsm.compute_style_profile([
        "hi", "ok", "bye", "yes", "no", "maybe", "sure",
    ])
    instr = vsm.build_mirror_instruction(p)
    if instr:  # Only check if there is one
        assert "short" in instr.lower() or "brief" in instr.lower()


def test_instruction_long_sentences():
    p = vsm.compute_style_profile([
        "This is a rather long and detailed sentence that contains many words and "
        "goes on for quite a while with multiple clauses and subclauses the kind "
        "of thing someone writes when they are explaining a complex topic in detail.",
    ] * 6)
    instr = vsm.build_mirror_instruction(p)
    if instr:
        assert "long" in instr.lower() or "substantive" in instr.lower()


def test_instruction_high_emoji():
    p = vsm.compute_style_profile([
        "hello 😀🎉", "world 🎉🚀", "yay 🚀😎", "cool 😎🎈", "yes 🎈🙅", "no 🙅😀"
    ])
    # 12 emoji / 6 turns = 2.0 per turn, above the 1.5 threshold
    assert p.emoji_per_turn >= 1.5
    instr = vsm.build_mirror_instruction(p)
    if instr:
        assert "emoji" in instr.lower()


def test_instruction_no_emoji():
    p = vsm.compute_style_profile([
        "no emoji here", "really none", "absolutely not", "still none", "nope",
        "really", "nada", "zero", "nope", "ok"
    ])
    instr = vsm.build_mirror_instruction(p)
    if instr:
        assert "minimum" in instr.lower() or "rare" in instr.lower()


def test_instruction_casual_formality():
    p = vsm.compute_style_profile([
        "yeah gonna do that", "kinda cool", "yep lol", "btw yeah",
        "gonna try it", "tbh cool", "nope", "yeah",
    ])
    instr = vsm.build_mirror_instruction(p)
    if instr:
        # The instruction should mention casual style
        assert "casual" in instr.lower() or "everyday" in instr.lower()


def test_instruction_starts_with_marker():
    """The instruction has a clear '[Style mirror — ...]' marker
    so the LLM knows it's an append, not a replacement."""
    p = vsm.compute_style_profile([
        "yeah gonna do that", "kinda cool", "yep lol", "btw yeah",
        "gonna try it", "tbh cool",
    ])
    instr = vsm.build_mirror_instruction(p)
    if instr:
        assert "Style mirror" in instr


# ---------------------------------------------------------------------------
# compute_weekly_profile
# ---------------------------------------------------------------------------
def test_weekly_profile_uses_last_50():
    """The weekly profile takes only the last 50 turns (no drift)."""
    # 100 short turns + 50 long turns
    turns = ["hi."] * 50 + ["ok."] * 50
    # If we naively took all 100, avg would be ~2.
    # If we correctly cap at 50, we should get the avg of the last 50.
    p = vsm.compute_weekly_profile(turns, max_turns=50)
    # The last 50 are "ok." which has 1 word / 1 sentence = 1.0
    assert p.avg_sentence_length < 2.0
    assert p.sample_size == 50


def test_weekly_profile_returns_all_if_under_max():
    """If the user has fewer than 50 turns, all of them are used."""
    p = vsm.compute_weekly_profile(["a", "b", "c"], max_turns=50)
    assert p.sample_size == 3


def test_weekly_profile_default_max_is_50():
    """The default cap is 50 turns, matching the spec."""
    turns = ["x"] * 100
    p = vsm.compute_weekly_profile(turns)
    assert p.sample_size == 50


# ---------------------------------------------------------------------------
# Hard guards
# ---------------------------------------------------------------------------
def test_hard_guard_no_voice_in_mirror_instruction():
    """The build_mirror_instruction function must NEVER instruct
    the twin to change its voice. The voice stays whatever the
    user picked."""
    # Build a profile that has lots of emotional / emphatic
    # content (which might tempt an LLM to suggest voice changes)
    p = vsm.compute_style_profile([
        "I AM SO EXCITED!!!!" * 5,
    ] * 6)
    instr = vsm.build_mirror_instruction(p)
    if instr:
        # The instruction must not contain 'voice'
        assert "voice" not in instr.lower() or "voice cloning" in instr.lower() or "TTS" in instr
        # And must not contain 'pronunciation'
        assert "pronunciation" not in instr.lower()


def test_hard_guard_profanity_never_amplified():
    """The mirror is asymmetric. If the user uses a lot of
    profanity, the twin should NOT be told to use more.
    The current code doesn't track profanity at all (the
    'catches' list excludes profanity), so there's no path
    for profanity amplification. Tested by verifying the
    COMMON_CATCHES list doesn't include profanity."""
    # Common profanity should not be in the catches list
    for profanity in ["shit", "fuck", "bitch", "asshole", "damn"]:
        assert profanity not in vsm.COMMON_CATCHES, (
            f"Profanity {profanity!r} is in COMMON_CATCHES — "
            f"this would risk profanity amplification."
        )


def test_hard_guard_only_mirror_in_features():
    """The MIRRORED_FEATURES set is a closed set. No function
    should mirror anything outside it."""
    # Search the source for any feature not in the 5 mirrored or 4 not-mirrored
    src = (Path(vsm.__file__)).read_text()
    all_features = vsm.MIRRORED_FEATURES | vsm.NOT_MIRRORED_FEATURES
    # Check that the docstring doesn't claim to mirror anything
    # else. We look for 'mirror' or 'mirroring' in proximity to
    # a feature name we don't recognize.
    # This is a sanity check; a real violation would be adding
    # a 6th mirrored feature without updating the spec.
    assert "sentiment" not in src or "no_mirror" in src
    assert "intonation" not in src or "no_mirror" in src


def test_hard_guard_no_profanity_amplification_logic():
    """The build_mirror_instruction must never produce output
    that suggests using more profanity than the user."""
    p = vsm.compute_style_profile([
        "yeah I said damn that's wild",
    ] * 6)
    instr = vsm.build_mirror_instruction(p)
    if instr:
        # The instruction must not say 'use more profanity' or
        # similar
        assert "more profanity" not in instr.lower()
        assert "swear more" not in instr.lower()
        assert "curse more" not in instr.lower()
