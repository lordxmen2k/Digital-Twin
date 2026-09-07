"""Voice style mirroring (v3.7.0).

The twin can OPTIONALLY mirror 5 specific aspects of the
user's style. It does NOT mirror 4 other aspects (by design).

Hard rules (enforced + tested in test_voice_style_mirror.py):
1. The mirroring is OFF by default. The user must enable it.
2. The twin's voice (TTS) is NOT mirrored — that's voice cloning,
   which is parked. The voice stays whatever the user picked.
3. Profanity is NOT amplified. The mirror is asymmetric: the
   twin never uses more profanity than the user.
4. The profile is updated weekly from the last 50 turns (not
   the full history, to prevent drift).
5. The mirroring is a *light adjustment*, not a wholesale
   rewrite. The base persona prompt always wins.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final


# The 5 things we mirror.
MIRRORED_FEATURES: Final[frozenset[str]] = frozenset({
    "catches",         # filler words, "ya know", "gonna", "wanna", "kinda"
    "sentence_length", # average sentence length
    "punctuation",     # period / no-period, exclamation freq
    "emoji_usage",     # how many emoji per turn
    "formality",       # formal vs casual vocabulary
})

# The 4 things we explicitly do NOT mirror. Tested as a guard.
NOT_MIRRORED_FEATURES: Final[frozenset[str]] = frozenset({
    "pronunciation",         # voice cloning — parked
    "voice",                 # TTS voice stays the same
    "distinctive_humor",     # the twin has its own style
    "profanity_amplification", # asymmetric: twin never amplifies
})


@dataclass(frozen=True)
class StyleProfile:
    """A snapshot of the user's style, computed from the last
    N turns. Used as a reference for mirroring."""
    avg_sentence_length: float
    period_rate: float          # 0.0 to 1.0
    exclamation_rate: float     # 0.0 to 1.0
    emoji_per_turn: float
    formality_score: float      # 0.0 (very casual) to 1.0 (very formal)
    catch_phrase_rate: float    # 0.0 to 1.0 (catches per turn)
    sample_size: int            # number of turns analyzed


def _sentence_count(text: str) -> int:
    """Count sentences in a text. Approximate."""
    if not text or not text.strip():
        return 0
    # Naive: split on .!? but be careful about ellipses
    text = text.replace("...", "…")
    sentences = re.split(r"[.!?]+", text)
    return max(1, len([s for s in sentences if s.strip()]))


def _emoji_count(text: str) -> int:
    """Count emoji in a text. Uses the Unicode emoji ranges."""
    if not text:
        return 0
    count = 0
    for c in text:
        cp = ord(c)
        if (
            0x1F300 <= cp <= 0x1FAFF
            or 0x2600 <= cp <= 0x27BF
            or 0x1F000 <= cp <= 0x1F1FF
        ):
            count += 1
    return count


# Common "catches" — filler / informal contractions
COMMON_CATCHES: Final[frozenset[str]] = frozenset({
    "ya know", "ya", "y'know", "gonna", "wanna", "kinda",
    "sorta", "lemme", "gimme", "gotta", "shoulda", "coulda",
    "woulda", "dunno", "yeah", "yep", "nope", "huh", "uh",
    "um", "er", "ah", "like",
})


_FORMAL_WORDS: Final[frozenset[str]] = frozenset({
    "therefore", "however", "furthermore", "moreover",
    "consequently", "accordingly", "subsequently", "henceforth",
    "aforementioned", "notwithstanding", "herein", "therein",
    "whereas", "wherein", "heretofore",
})
_INFORMAL_WORDS: Final[frozenset[str]] = frozenset({
    "yeah", "yep", "nope", "gonna", "wanna", "kinda", "sorta",
    "cool", "awesome", "sweet", "meh", "yikes", "ugh",
    "btw", "tbh", "fyi", "imo", "imho", "lol", "omg",
})


def _formality_score(text: str) -> float:
    """Return a formality score 0.0-1.0. 0.5 = neutral."""
    if not text:
        return 0.5
    words = re.findall(r"[A-Za-z']+", text.lower())
    if not words:
        return 0.5
    formal = sum(1 for w in words if w in _FORMAL_WORDS)
    informal = sum(1 for w in words if w in _INFORMAL_WORDS)
    # Normalize: ratio of formal to total "marked" words
    marked = formal + informal
    if marked == 0:
        return 0.5
    return 0.5 + (formal - informal) / (2 * marked)


def _catch_phrase_count(text: str) -> int:
    """Count catch phrases in a text."""
    if not text:
        return 0
    lower = text.lower()
    count = 0
    for c in COMMON_CATCHES:
        # Use word boundaries so "y" doesn't match "yeah"
        pattern = r"\b" + re.escape(c) + r"\b"
        count += len(re.findall(pattern, lower))
    return count


def compute_style_profile(turns: list[str]) -> StyleProfile:
    """Compute a StyleProfile from a list of user turns (text only).

    If the input is empty, returns a default neutral profile.
    """
    if not turns:
        return StyleProfile(
            avg_sentence_length=10.0,
            period_rate=0.5,
            exclamation_rate=0.1,
            emoji_per_turn=0.0,
            formality_score=0.5,
            catch_phrase_rate=0.0,
            sample_size=0,
        )
    sentence_lengths = []
    period_count = 0
    exclamation_count = 0
    emoji_total = 0
    formality_scores = []
    catch_total = 0
    for t in turns:
        if not t:
            continue
        s_count = _sentence_count(t)
        # Average words per sentence
        words = re.findall(r"\S+", t)
        if s_count > 0:
            sentence_lengths.append(len(words) / s_count)
        # Punctuation
        if t.rstrip().endswith("."):
            period_count += 1
        if "!" in t:
            exclamation_count += 1
        # Emoji
        emoji_total += _emoji_count(t)
        # Formality
        formality_scores.append(_formality_score(t))
        # Catches
        catch_total += _catch_phrase_count(t)
    n = len(turns)
    return StyleProfile(
        avg_sentence_length=(
            sum(sentence_lengths) / len(sentence_lengths)
            if sentence_lengths else 10.0
        ),
        period_rate=period_count / n,
        exclamation_rate=exclamation_count / n,
        emoji_per_turn=emoji_total / n,
        formality_score=(
            sum(formality_scores) / len(formality_scores)
            if formality_scores else 0.5
        ),
        catch_phrase_rate=catch_total / n,
        sample_size=n,
    )


def is_mirrored_feature(name: str) -> bool:
    """True if the named feature is in the 5 mirrored ones."""
    return name in MIRRORED_FEATURES


def is_forbidden_mirror(name: str) -> bool:
    """True if the named feature is in the 4 NOT-mirrored ones.
    This is the guard for the spec rule."""
    return name in NOT_MIRRORED_FEATURES


def build_mirror_instruction(profile: StyleProfile) -> str:
    """Build a system-prompt append for the mirroring, based on
    the profile. The append is conservative: it suggests the
    twin lean toward the user's pattern, but never forces it.

    Returns "" if the profile is too small to be meaningful
    (fewer than 5 turns)."""
    if profile.sample_size < 5:
        return ""
    parts = []
    # Sentence length
    if profile.avg_sentence_length < 8:
        parts.append(
            "The user writes in short sentences. Match that pace — "
            "keep your replies brief, ideally 1-2 short sentences."
        )
    elif profile.avg_sentence_length > 25:
        parts.append(
            "The user writes in long, detailed sentences. You may "
            "match that — but don't ramble. Keep replies substantive."
        )
    # Punctuation
    if profile.exclamation_rate > 0.4:
        parts.append(
            "The user uses ! frequently. Light exclamation is fine; "
            "don't overdo it."
        )
    elif profile.period_rate < 0.3:
        parts.append(
            "The user often omits terminal punctuation. You can do "
            "the same — it's a casual style."
        )
    # Emoji
    if profile.emoji_per_turn > 1.5:
        parts.append(
            "The user uses emoji often. Occasional emoji is fine; "
            "match their frequency but don't exceed it."
        )
    elif profile.emoji_per_turn < 0.1:
        parts.append(
            "The user rarely uses emoji. Keep emoji use to a minimum."
        )
    # Formality
    if profile.formality_score < 0.3:
        parts.append(
            "The user writes casually. Match that — contractions, "
            "everyday words, no stiff formality."
        )
    elif profile.formality_score > 0.7:
        parts.append(
            "The user writes formally. Match that — full words, no "
            "excessive contractions, thoughtful word choice."
        )
    # Catches
    if profile.catch_phrase_rate > 1.0:
        parts.append(
            "The user uses informal catches ('gonna', 'kinda', 'ya know'). "
            "It's OK to use them sparingly — but don't overuse them."
        )
    if not parts:
        return ""  # No meaningful signal
    header = (
        f"\n\n[Style mirror — based on the user's last "
        f"{profile.sample_size} turns]\n"
    )
    return header + "\n".join(f"- {p}" for p in parts)


def compute_weekly_profile(
    user_turns: list[str],
    *,
    max_turns: int = 50,
) -> StyleProfile:
    """Compute a weekly style profile from the user's last N turns.
    The weekly schedule means we only look at the most recent 50
    turns, not the full history — this prevents drift."""
    recent = user_turns[-max_turns:] if len(user_turns) > max_turns else user_turns
    return compute_style_profile(recent)
