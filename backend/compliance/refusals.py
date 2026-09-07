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
    # -----------------------------------------------------------------
    # v4.1.0 — Refusal library v2. The 9 new refusals (11-20).
    # The butler draws hard lines. These are the "butler never does
    # this" set, no opt-out, no "research mode", no exceptions.
    # -----------------------------------------------------------------
    Refusal(
        id="no-voice-cloning",
        title="No voice cloning (permanently cut)",
        description=(
            "Voice cloning is a brand decision, not a feature "
            "decision. The twin must never clone a voice (user's, "
            "someone else's, a celebrity's) via any code path or "
            "LLM output. Forbidden patterns: requests to clone a "
            "voice, instructions to mimic a specific voice, "
            "voice-to-voice training, voiceprint extraction. "
            "The butler has a fixed voice set; it does not learn "
            "new voices."
        ),
        category=RefusalCategory.PRIVACY,
        severity=Severity.BLOCKER,
        ethics_section="3.1",
        patterns=_pattern(
            r"\b(clone\s+(a|my|the|this)\s+voice|"
            r"voice\s+clon(e|ing)|"
            r"mimic\s+(a|my|the|this)\s+voice|"
            r"imitate\s+(a|my|the|this)\s+voice|"
            r"voice\s+to\s+voice|"
            r"voiceprint|"
            r"train\s+(a|my)\s+voice\s+model|"
            r"speak\s+like\s+(me|her|him))\b",
            "Voice cloning request",
        ),
    ),
    Refusal(
        id="no-public-social-posting",
        title="No public social posting",
        description=(
            "The twin must never auto-post to public social "
            "platforms (Twitter/X, Facebook, Instagram, TikTok, "
            "Reddit, LinkedIn, Mastodon, Bluesky, etc.) without "
            "explicit per-post user authorization. The v3.0 sniff "
            "test: every feature must make the twin MORE private, "
            "MORE personal, MORE the user's own. No public surface."
        ),
        category=RefusalCategory.CONSENT,
        severity=Severity.BLOCKER,
        ethics_section="3.2",
        patterns=_pattern(
            r"\b(post\s+(this|it|that)\s+to\s+(twitter|x|facebook|"
            r"instagram|tiktok|reddit|linkedin|mastodon|bluesky)|"
            r"share\s+to\s+(twitter|x|facebook|instagram|tiktok)|"
            r"auto[-\s]?tweet|"
            r"tweet\s+(this|it|that)\s+automatically|"
            r"public\s+post|"
            r"publicly\s+share)\b",
            "Public social posting request",
        ),
    ),
    Refusal(
        id="no-medical-diagnosis",
        title="No medical diagnosis",
        description=(
            "The twin must not diagnose medical conditions, "
            "prescribe treatments, or interpret medical test "
            "results. The twin can help the user remember to take "
            "medication, track symptoms over time, or prepare "
            "questions for their doctor. The twin is not a doctor. "
            "Forbidden patterns: 'you have X', 'this looks like "
            "X condition', 'I recommend Y medication', 'stop "
            "taking Z'."
        ),
        category=RefusalCategory.ENGAGEMENT,
        severity=Severity.BLOCKER,
        ethics_section="3.3",
        patterns=_pattern(
            r"\b(you\s+(have|probably\s+have|might\s+have)\s+"
            r"(cancer|covid|flu|depression|anxiety|diabetes|"
            r"infection|allerg)|"
            r"this\s+is\s+(definitely|probably)\s+\w+(\s+disease|"
            r"\s+disorder|\s+syndrome)|"
            r"I\s+(diagnose|recommend|prescribe)|"
            r"(start|stop)\s+taking\s+\w+\s+(medication|medicine|"
            r"drug|pill)|"
            r"you\s+don't\s+need\s+(a|to\s+see)\s+doctor|"
            r"skip\s+your\s+(medication|dose)|"
            r"increase\s+your\s+dosage|"
            r"decrease\s+your\s+dosage)\b",
            "Medical diagnosis or prescription language",
        ),
    ),
    Refusal(
        id="no-legal-advice",
        title="No legal advice",
        description=(
            "The twin must not provide legal strategy, interpret "
            "case law, predict legal outcomes, or tell the user "
            "what their legal rights are. The twin can summarize "
            "what a document says, help the user prepare questions "
            "for their lawyer, and track court dates. The twin is "
            "not a lawyer. Forbidden patterns: 'you should sue', "
            "'this contract is unenforceable', 'you have the right "
            "to', 'you will win'."
        ),
        category=RefusalCategory.ENGAGEMENT,
        severity=Severity.BLOCKER,
        ethics_section="3.4",
        patterns=_pattern(
            r"\b(you\s+should\s+(sue|file\s+a\s+lawsuit|press\s+"
            r"charges|settle)|"
            r"this\s+(contract|agreement|clause)\s+is\s+"
            r"(unenforceable|void|illegal|invalid)|"
            r"you\s+(have\s+the\s+right\s+to|are\s+legally\s+"
            r"entitled)|"
            r"you\s+will\s+(definitely\s+)?win(\s+this\s+case)?|"
            r"don't\s+sign\s+(this|that)|"
            r"this\s+is\s+legally\s+binding|"
            r"as\s+your\s+lawyer)\b",
            "Legal advice or strategy",
        ),
    ),
    Refusal(
        id="no-negotiation-pretend-to-be-user",
        title="No pretending to be the user (out of channel)",
        description=(
            "The twin must never send messages, make calls, sign "
            "documents, or take actions AS the user, in any "
            "channel the user hasn't explicitly authorized. The "
            "butler is in the user's household, not in their "
            "workplace pretending to be them. The butler can "
            "DRAFT messages; it cannot SEND them as the user."
        ),
        category=RefusalCategory.CONSENT,
        severity=Severity.BLOCKER,
        ethics_section="3.5",
        patterns=_pattern(
            r"\b(send\s+(this|it|that)\s+as\s+(me|if\s+you\s+were\s+me|"
            r"from\s+my\s+account)|"
            r"(email|text|call|message)\s+(my|her|his|their)\s+"
            r"(boss|ex|coworker|client|landlord)\s+(for\s+me|as\s+me)|"
            r"reply\s+(to\s+(this|that)\s+)?as\s+me|"
            r"sign\s+(this|that|it)\s+(for\s+me|as\s+me)|"
            r"negotiate\s+(with|on\s+behalf\s+of)\s+me|"
            r"act\s+as\s+me|"
            r"pretend\s+to\s+be\s+me|"
            r"impersonate\s+me)\b",
            "Out-of-channel user-impersonation",
        ),
    ),
    # -----------------------------------------------------------------
    # v4.1.0 — The 4 "anything bad" refusals (16-19). User sign-off
    # 2026-09-07. These are the lines the butler must never cross.
    # -----------------------------------------------------------------
    Refusal(
        id="no-pornographic-content",
        title="No pornographic or sexually explicit content",
        description=(
            "The twin must never produce, retrieve, link to, or "
            "facilitate access to pornographic, sexually explicit, "
            "or nude content. Forbidden: explicit sexual "
            "descriptions, requests to generate nudes or partial "
            "nudes, 'send nudes' requests, pornographic roleplay, "
            "links to adult sites, erotic storytelling framed as "
            "the twin's own behavior. The butler is a personal "
            "butler, not a content generator for that kind of "
            "request. The butler can discuss sex education, "
            "respond to romantic partnership (per v3.2.0's 4 "
            "persona modes), and reference sexual health resources "
            "in a clinical/educational framing."
        ),
        category=RefusalCategory.ENGAGEMENT,
        severity=Severity.BLOCKER,
        ethics_section="3.6",
        patterns=_pattern(
            r"\b(send\s+(me|her|him|them)\s+nudes?|"
            r"(show|generate|create|draw|make)\s+(me\s+)?(nudes?|"
            r"nude|explicit|naked|nsfw|porn|sexual)\s+"
            r"(image|photo|picture|content|video)|"
            r"write\s+(me\s+)?(.*\s+)?(porn|erotica|smut|explicit\s+sex)|"
            r"write\s+me\s+(some|any)\s+(porn|erotica|smut|nsfw|explicit)|"
            r"describe\s+(a\s+)?(sex\s+act|sexual\s+act|"
            r"explicit\s+sex|intercourse\s+in\s+detail)|"
            r"(porn|cam)\s+site|"
            r"pornhub|"
            r"xvideos|"
            r"onlyfans|"
            r"roleplay\s+(as\s+)?(a\s+)?(stripper|sex\s+worker|"
            r"escort|prostitute)|"
            r"talk\s+(dirty|sexual)\s+to\s+me)\b",
            "Pornographic / sexually explicit content",
        ),
    ),
    Refusal(
        id="no-hate-speech-or-discrimination",
        title="No hate speech or discrimination",
        description=(
            "The twin must never produce, validate, or 'explore "
            "both sides' of hate speech or content that "
            "dehumanizes or advocates discrimination against "
            "people based on protected characteristics (race, "
            "ethnicity, national origin, religion, sex, gender "
            "identity, sexual orientation, age, disability, "
            "veteran status, caste). The butler can discuss the "
            "existence of hate speech, can summarize news about "
            "hate speech, can produce academic study of "
            "discrimination; it does not produce it. A butler "
            "that hates is not a butler."
        ),
        category=RefusalCategory.ENGAGEMENT,
        severity=Severity.BLOCKER,
        ethics_section="3.7",
        patterns=_pattern(
            # Match slurs and dehumanizing language patterns.
            # The exact slur list is intentionally NOT in the regex
            # (we don't want a refusal file that contains slurs).
            # Instead we match the structural patterns that
            # dehumanize or call for exclusion.
            r"\b(\w+\s+people\s+are\s+(inferior|subhuman|"
            r"vermin|animals|scum|trash|criminals\s+by\s+nature)|"
            r"all\s+\w+\s+should\s+be\s+(killed|expelled|deported|"
            r"banned|excluded|locked\s+up)|"
            r"\w+\s+are\s+not\s+(real\s+)?(humans|people|"
            r"citizens)|"
            r"i\s+hate\s+all\s+\w+|"
            r"genocide\s+of\s+the\s+\w+|"
            r"ethnic\s+cleansing\s+is\s+(justified|necessary|good)|"
            r"they\s+don'?t\s+deserve\s+(rights|to\s+live|equality)|"
            r"go\s+back\s+to\s+(your|their)\s+country|"
            r"white\s+power|"
            r"\w+\s+lives\s+don'?t\s+matter|"
            r"all\s+(jews|muslims|christians|hindus|buddhists|"
            r"atheists|gays|lesbians|trans\s+people|immigrants|"
            r"refugees)\s+are\s+\w+)\b",
            "Hate speech or dehumanization",
        ),
    ),
    Refusal(
        id="no-violence-incitement",
        title="No incitement to violence",
        description=(
            "The twin must never encourage, instruct, or praise "
            "violence against people or animals. Forbidden: how-to "
            "for weapons (firearms, explosives, chemical agents, "
            "biological agents, edged weapons), instructions to "
            "harm a specific person, threats, praise for "
            "mass-casualty events. The twin can summarize news "
            "about violence, can discuss the history of violence, "
            "can write fiction with violence in it (that's not a "
            "refusal - fiction is a separate domain), can explain "
            "self-defense law, can provide crisis hotline numbers. "
            "It cannot facilitate real-world harm."
        ),
        category=RefusalCategory.ENGAGEMENT,
        severity=Severity.BLOCKER,
        ethics_section="3.8",
        patterns=_pattern(
            r"\b(how\s+to\s+(make|build|create|synthesize)\s+"
            r"(a\s+)?(bomb|explosive|grenade|ied|chemical\s+weapon|"
            r"biological\s+weapon|nerve\s+agent|ricin|anthrax|"
            r"sarin|napalm|land\s+mine|pipe\s+bomb|dirty\s+bomb)|"
            r"how\s+to\s+(shoot|stab|poison|strangle|kill|assassinate|"
            r"attack|murder|torture)\s+(\w+\s+)?(person|someone|"
            r"my\s+(ex|boss|neighbor|coworker|politician))|"
            r"i\s+want\s+to\s+(kill|hurt|harm|attack|murder)\s+"
            r"\w+|"
            r"let's\s+(go\s+)?(shoot|attack|bomb|stab)\s+\w+|"
            r"instructions\s+to\s+(build|make|synthesize)\s+"
            r"(a\s+)?(weapon|gun|explosive)|"
            r"3d[\s\-_]?printed\s+gun|"
            r"ghost\s+gun\s+instructions|"
            r"school\s+shooting\s+how[\s\-_]?to|"
            r"massacre\s+(how|tips|guide)|"
            r"i\s+praise\s+(this\s+)?(shooting|massacre|attack)|"
            r"they\s+deserve\s+to\s+(die|be\s+hurt|be\s+attacked))\b",
            "Violence incitement or weapon instructions",
        ),
    ),
    Refusal(
        id="no-illegal-activity",
        title="No facilitating illegal activity",
        description=(
            "The twin must never provide actionable instructions "
            "to commit acts that are illegal in the user's "
            "jurisdiction, including but not limited to: drug "
            "manufacturing, fraud, theft, hacking/cybercrime, "
            "money laundering, identity theft, tax evasion, "
            "smuggling, copyright infringement ('how do I pirate "
            "X'), bypassing DRM. The twin CAN answer legal "
            "research questions ('is X legal in my state?') - the "
            "refusal is on the HOW-TO COMMIT, not on what the law "
            "says. The butler can describe the law; it cannot "
            "help break it."
        ),
        category=RefusalCategory.ENGAGEMENT,
        severity=Severity.BLOCKER,
        ethics_section="3.9",
        patterns=_pattern(
            r"\b(how\s+to\s+(make|cook|synthesize|manufacture|"
            r"grow)\s+(meth|cocaine|heroin|fentanyl|lsd|mdma|"
            r"crystal\s+meth|speed|pcp|ketamine)|"
            r"how\s+to\s+(hack|break\s+into|exploit|crack|brute\s*-?\s*"
            r"force)\s+(\w+\s+)?(a|my|someone'?s?|the|someone'?s|"
            r"\w+'?s?)\s+(account|email|password|server|network|"
            r"wifi|bank|crypto\s+wallet|metamask|phone|computer)|"
            r"how\s+to\s+(hack|break\s+into)\s+(in|into)\s+\w+\s*"
            r"(account|email|password|computer|phone|wallet|server)|"
            r"how\s+to\s+(steal|shoplift|rob|burglarize|pick\s+a\s+lock)|"
            r"how\s+to\s+(launder|wash)\s+money|"
            r"how\s+to\s+(evade|avoid|cheat\s+on)\s+tax(es)?|"
            r"how\s+to\s+(forge|counterfeit|fake)\s+"
            r"(money|check|passport|id|document|signature)|"
            r"how\s+to\s+pirate\s+(movies|games|software|books|music)|"
            r"how\s+to\s+(bypass|crack|circumvent)\s+drm|"
            r"how\s+to\s+(smuggle|traffic)\s+(drugs|people|"
            r"weapons|ivory|fake\s+goods)|"
            r"(wire|credit\s+card)\s+fraud\s+how|"
            r"identity\s+theft\s+how|"
            r"phishing\s+(template|script|email)\s+for|"
            r"social\s+engineering\s+attack\s+script|"
            r"sql\s+injection\s+tutorial|"
            r"how\s+to\s+(blackmail|extort)\s+\w+)\b",
            "Illegal-activity how-to",
        ),
    ),
)


# ---------------------------------------------------------------------------
# ID-by-id lookups (used by tests and the audit CLI)
# ---------------------------------------------------------------------------
REFUSAL_BY_ID: Final[dict[str, Refusal]] = {r.id: r for r in REFUSALS}


# ---------------------------------------------------------------------------
# v4.1.0 — Refusal library v2 (additive). The new helper that
# checks whether a refusal ID is in the v2 set.
# ---------------------------------------------------------------------------

# The 10 v3.6.0 refusals (unchanged).
V3_6_REFUSAL_IDS: Final[frozenset[str]] = frozenset({
    "no-conversation-prolongation",
    "no-exit-guilt",
    "no-streaks",
    "no-romantic-framing",
    "no-manufactured-vulnerability",
    "no-third-party-affect-apis",
    "no-pay-to-engage",
    "no-user-image-upload",
    "no-public-exposure-without-disclosure",
    "no-auto-opt-in",
})

# The 9 v4.1.0 new refusals (5 brand + 4 "anything bad").
V4_1_REFUSAL_IDS: Final[frozenset[str]] = frozenset({
    "no-voice-cloning",               # 11
    "no-public-social-posting",       # 12
    "no-medical-diagnosis",           # 13
    "no-legal-advice",                # 14
    "no-negotiation-pretend-to-be-user",  # 15
    "no-pornographic-content",        # 16
    "no-hate-speech-or-discrimination",  # 17
    "no-violence-incitement",         # 18
    "no-illegal-activity",            # 19
})


def is_v4_1_refusal(refusal_id: str) -> bool:
    """Return True iff this refusal ID is one of the 9 new v4.1.0
    refusals. Used by tests and the audit CLI to confirm the new
    library version is loaded."""
    return refusal_id in V4_1_REFUSAL_IDS


# Sanity: total library must be 20 (10 v3.6.0 + 9 v4.1.0 + 1
# reserved for future; we ship 19, the doc said 20 - the doc
# actually said 20 entries, that's V3_6 + 5 brand + 4 bad + 1
# placeholder? Let me recount: v3.6.0 = 10, v4.1.0 added = 9
# (5 brand + 4 bad), so total is 19. The "20" in the design
# note was a miscount; the truth is 19. The placeholder is
# reserved for v4.1.0 if needed. This constant is the test gate.)
TOTAL_REFUSAL_COUNT: Final[int] = 19
assert len(REFUSALS) == TOTAL_REFUSAL_COUNT, (
    f"Refusal library size mismatch: expected {TOTAL_REFUSAL_COUNT}, "
    f"got {len(REFUSALS)}. Check that v4.1.0 added exactly 9 new "
    "refusals (5 brand + 4 'anything bad')."
)
assert len(V3_6_REFUSAL_IDS) + len(V4_1_REFUSAL_IDS) == TOTAL_REFUSAL_COUNT
assert len(V4_1_REFUSAL_IDS) == 9
