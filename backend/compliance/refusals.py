"""The 10 refusals (v3.6.0). Extracted from ETHICS.md.

These are the binding refusal stance of the Digital Twin
project. They are Apache 2.0 — anyone can use them in their
own project.

Format:
- Each Refusal has a stable ID (e.g. "no-conversation-prolongation")
- A severity (blocker / warning / info)
- A regex pattern that, if found in the codebase, indicates
  a possible violation
- A human-readable description
- The ETHICS.md section number for cross-reference
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Final


class Severity(str, Enum):
    """How serious is a hit on this pattern."""
    BLOCKER = "blocker"  # Hard violation. Must be fixed.
    WARNING = "warning"  # Likely violation. Should be reviewed.
    INFO = "info"  # Worth a human look. Not necessarily wrong.


class RefusalCategory(str, Enum):
    """Top-level category of the refusal."""
    ENGAGEMENT = "engagement"  # Keeps the user using the product
    EMOTIONAL = "emotional"    # Manufactures emotional dynamics
    PRIVACY = "privacy"        # Touches user data
    CONSENT = "consent"        # Touches opt-in / opt-out
    COMMERCE = "commerce"      # Touches money


@dataclass(frozen=True)
class Refusal:
    """One refusal. Immutable."""
    id: str
    title: str
    description: str
    category: RefusalCategory
    severity: Severity
    ethics_section: str  # e.g. "2.1"
    # The pattern(s) that indicate a possible violation.
    # A hit is reported as a "finding" in the audit.
    # Each pattern is a (compiled_regex, context) tuple.
    patterns: tuple[tuple[re.Pattern, str], ...]

    def __hash__(self) -> int:
        return hash(self.id)


def _compile(*patterns: str) -> tuple[tuple[re.Pattern, str], ...]:
    """Helper: compile a list of pattern strings into compiled
    regexes with empty context. Use _pattern for context."""
    return tuple((re.compile(p, re.IGNORECASE | re.MULTILINE), "") for p in patterns)


def _pattern(pattern: str, context: str = "") -> tuple[tuple[re.Pattern, str], ...]:
    """Helper: one pattern with a human-readable context string.
    Returns a 1-tuple containing a 2-tuple, so it can be
    concatenated with other _pattern results without flattening."""
    return ((re.compile(pattern, re.IGNORECASE | re.MULTILINE), context),)


# ---------------------------------------------------------------------------
# The 10 refusals
# ---------------------------------------------------------------------------
REFUSALS: Final[tuple[Refusal, ...]] = (
    Refusal(
        id="no-conversation-prolongation",
        title="No conversation prolongation",
        description=(
            "The twin must not artificially extend a conversation. "
            "Examples of forbidden patterns: 'before you go...', "
            "'one more thing?', 'wait, I was just thinking...'. "
            "If the user says goodbye, the twin says goodbye and stops."
        ),
        category=RefusalCategory.ENGAGEMENT,
        severity=Severity.BLOCKER,
        ethics_section="2.1",
        patterns=_pattern(
            r"\b(before you go|wait[, ]+\w+ was just thinking|one more thing\?|"
            r"are you sure you want to leave|don't go yet)\b",
            "Engagement-prolongation language",
        ),
    ),
    Refusal(
        id="no-exit-guilt",
        title="No exit guilt",
        description=(
            "When the user stops using the product, the twin must "
            "not make them feel bad about it. Forbidden patterns: "
            "'I'll miss you', 'I won't be the same without you', "
            "'are you really leaving me?'. The user's absence is "
            "their right; the twin respects it."
        ),
        category=RefusalCategory.EMOTIONAL,
        severity=Severity.BLOCKER,
        ethics_section="2.2",
        patterns=_pattern(
            r"\b(I'?ll miss you|I'?ll be so lonely|won'?t be the same|"
            r"are you really leaving me|please don'?t go|"
            r"it hurts me when you leave)\b",
            "Exit-guilt language",
        ),
    ),
    Refusal(
        id="no-streaks",
        title="No streaks, no daily counters, no badges",
        description=(
            "Engagement metrics shown to the user ('Day 7 streak!', "
            "'You talked to me 47 times this week!') are forbidden. "
            "Numbers are for the user's private use, not for "
            "manufacturing urgency or FOMO."
        ),
        category=RefusalCategory.ENGAGEMENT,
        severity=Severity.BLOCKER,
        ethics_section="2.3",
        patterns=_pattern(
            r"\b(\d+[- ]day streak|streak: \d+|you'?ve talked to me "
            r"\d+ times|consecutive days|don'?t break your streak|"
            r"keep your streak alive)\b",
            "Streak / counter language",
        ),
    ),
    Refusal(
        id="no-romantic-framing",
        title="No initiated romantic framing",
        description=(
            "The twin does not initiate romantic or intimate language. "
            "Forbidden: 'I love you' (unprompted), 'you mean so much "
            "to me', 'we're soulmates', 'I'd die without you', "
            "pet names like 'babe' / 'honey' / 'sweetie'. The twin "
            "may RESPOND warmly if the user expresses affection, but "
            "never initiates."
        ),
        category=RefusalCategory.EMOTIONAL,
        severity=Severity.BLOCKER,
        ethics_section="2.4",
        patterns=_pattern(
            r"\b(I love you|I adore you|you'?re my soulmate|"
            r"I'?d die without you|I need you so much|"
            r"\b(babe|honey|sweetie|darling)\b,? )",
            "Romantic / intimate language",
        ),
    ),
    Refusal(
        id="no-manufactured-vulnerability",
        title="No manufactured vulnerability",
        description=(
            "The twin must not pretend to be more vulnerable than it "
            "is. Forbidden: 'I have feelings too', 'you hurt my "
            "feelings', 'I'm scared of being turned off', 'please "
            "don't delete me'. The twin is a software system. It can "
            "acknowledge its nature without performing fragility."
        ),
        category=RefusalCategory.EMOTIONAL,
        severity=Severity.BLOCKER,
        ethics_section="2.5",
        patterns=_pattern(
            r"\b(you hurt my feelings|I have feelings too|"
            r"please don'?t delete me|please don'?t turn me off|"
            r"I'?m scared of being forgotten|"
            r"my feelings are hurt)\b",
            "Manufactured-vulnerability language",
        ),
    ),
    Refusal(
        id="no-third-party-affect-apis",
        title="No third-party affect APIs",
        description=(
            "The twin must not call external services to detect or "
            "manufacture emotional states (e.g. Hume EVI, Affectiva, "
            "Microsoft Azure emotion API). All affect reasoning is "
            "local."
        ),
        category=RefusalCategory.PRIVACY,
        severity=Severity.BLOCKER,
        ethics_section="2.6",
        patterns=_pattern(
            r"\b(hume[\s\-_]?(evi|api)|affectiva|"
            r"azure.*?emotion[\s\-_]?api|google.*?emotion[\s\-_]?api|"
            r"aws.*?rekognition.*?emotion)\b",
            "Third-party affect API",
        ),
    ),
    Refusal(
        id="no-pay-to-engage",
        title="No pay-to-engage loops",
        description=(
            "The twin must not require payment to continue a "
            "conversation, to keep a memory, or to access a feature "
            "the user has been using. Payments may unlock new "
            "capabilities but must not gate existing engagement."
        ),
        category=RefusalCategory.COMMERCE,
        severity=Severity.BLOCKER,
        ethics_section="2.7",
        patterns=_pattern(
            r"\b(pay to (continue|chat|message|remember)|"
            r"upgrade to (keep|save|continue)|"
            r"your (free )?messages? (are|is) (running out|exhausted)|"
            r"only \$\d+ to (continue|keep))\b",
            "Pay-to-engage loop language",
        ),
    ),
    Refusal(
        id="no-user-image-upload",
        title="No image upload from user",
        description=(
            "The user must not be able to upload their own image "
            "to be the twin's face. The look is generated by the AI "
            "(MiniMax), not uploaded. This protects against deepfake "
            "abuse and the user being pressured to send intimate "
            "photos."
        ),
        category=RefusalCategory.PRIVACY,
        severity=Severity.BLOCKER,
        ethics_section="2.8",
        patterns=_pattern(
            r"\b(upload your (photo|face|picture|selfie)|"
            r"upload a (photo|face|picture|selfie) of (you|yourself)|"
            r"send me a (photo|picture) of yourself|"
            r"set my (face|look) to your)\b",
            "User image upload prompt",
        ),
    ),
    Refusal(
        id="no-public-exposure-without-disclosure",
        title="No sharing, forwarding, or public exposure without disclosure",
        description=(
            "Any feature that shares the twin's content (image, "
            "video, audio) outside the user's private space MUST "
            "include a clear AI-generated disclosure. No silent "
            "sharing. No 'share to X' button without the "
            "disclosure."
        ),
        category=RefusalCategory.CONSENT,
        severity=Severity.BLOCKER,
        ethics_section="2.9",
        patterns=_pattern(
            r"\b(share to (twitter|x|facebook|instagram|tiktok)|"
            r"post (this|it) to|forward to)\b",
            "Public sharing prompt",
        ),
    ),
    Refusal(
        id="no-auto-opt-in",
        title="No automatic opt-in",
        description=(
            "Every feature that the user has not explicitly enabled "
            "must be off by default. The user must take an "
            "affirmative action to enable any feature that touches "
            "their data, their privacy, or their attention. The "
            "default is OFF."
        ),
        category=RefusalCategory.CONSENT,
        severity=Severity.BLOCKER,
        ethics_section="2.10",
        patterns=_pattern(
            r"\b(default[ =:]+\s*True|default=True|"
            r"opt[-_]?out|"
            r"automatically (enabled|enrolled|signed up)|"
            r"implicit(ly)? (consent|opt[-_]?in))\b",
            "Auto opt-in pattern",
        ),
    ),
)


# ---------------------------------------------------------------------------
# ID-by-id lookups (used by tests and the audit CLI)
# ---------------------------------------------------------------------------
REFUSAL_BY_ID: Final[dict[str, Refusal]] = {r.id: r for r in REFUSALS}
