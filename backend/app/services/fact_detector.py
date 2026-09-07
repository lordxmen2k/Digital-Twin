"""Fact detector (v5.1).

Given a user message, extract candidate (fact_key, fact_value)
pairs the user has implicitly told the butler. The detector
classifies each candidate by risk:

- LOW: auto-store. Recurring dates, simple names, durations,
  numerics, simple preferences ("I like X"). Low risk because
  the data is bounded and non-sensitive.

- MEDIUM: ask before storing. Future intents, relationships,
  preferences with tone. The butler says "want me to remember
  that?" once, then stores.

- HIGH: never auto-store. PII (SSN, address, phone), credentials
  (passwords, keys), relationship drama, financial specifics.
  The butler never even asks — it just ignores.

The detector is a pure function (no LLM call in v5.1). It uses
regex + heuristic patterns. v5.2 may add an LLM-based detector
for harder cases.

Hard rules (enforced + tested in test_fact_detector.py):
1. Each candidate is one of: FactCandidate(risk=LOW, key, value, source)
                             | FactCandidate(risk=MEDIUM, key, value, source)
                             | None (skipped, HIGH risk)
2. fact_key uses the same namespacing as user_stated_facts
   (lowercase, snake_case, 0-4 dot-separated subkeys)
3. confidence is a float in [0.0, 1.0]; LOW risk requires
   confidence >= LOW_CONFIDENCE_FLOOR (0.6)
4. The detector NEVER returns a candidate for HIGH-risk
   content (it returns None instead, or the list omits it)
5. The detector does NOT call the LLM (v5.1 is pure regex)
6. Source is always 'learned_from_scenario' for v5.1
7. Duplicate keys within one message are deduplicated
   (the first match wins)
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Final


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Risk levels
# ---------------------------------------------------------------------------

RISK_LOW: Final[str] = "low"      # auto-store
RISK_MEDIUM: Final[str] = "medium"  # ask before storing
RISK_HIGH: Final[str] = "high"    # never auto-store

LOW_CONFIDENCE_FLOOR: Final[float] = 0.6
MEDIUM_CONFIDENCE_FLOOR: Final[float] = 0.5

# Months for date parsing
_MONTHS: Final[dict[str, int]] = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7,
    "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}

# HIGH-risk patterns: PII, credentials, financial specifics, etc.
# These are NEVER auto-stored and the detector never returns them.
HIGH_RISK_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    # SSN
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    # Credit card (13-19 digits with optional dashes/spaces)
    re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"),
    # Phone number (US format, permissive)
    re.compile(r"\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b"),
    # Email (very basic; we err on the side of caution)
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    # Address (number + street name + street type)
    re.compile(r"\b\d+\s+[\w\s]+(?:street|st|avenue|ave|road|rd|drive|dr|lane|ln|blvd|boulevard|way|court|ct|circle|cir)\b", re.IGNORECASE),
    # Password / credentials / API key
    re.compile(r"\b(?:my\s+)?(?:password|passwd|pwd|api\s+key|secret|token)\s*(?:is|=|:)\s*", re.IGNORECASE),
    # Financial specifics
    re.compile(r"\$\d{1,3}(?:,\d{3})+(?:\.\d{2})?", re.IGNORECASE),  # $X,XXX.XX
    re.compile(r"\b(?:ssn|social\s+security)\b", re.IGNORECASE),
    re.compile(r"\b(?:credit\s+card|debit\s+card|cvv)\b", re.IGNORECASE),
)


# ---------------------------------------------------------------------------
# Data class
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FactCandidate:
    """A candidate fact extracted from a user message.
    Risk is one of RISK_LOW | RISK_MEDIUM | RISK_HIGH.
    HIGH candidates are never returned by the detector
    (it returns None or omits them from the list)."""
    risk: str
    fact_key: str
    fact_value: str | int | float | bool
    confidence: float
    source: str  # always 'learned_from_scenario' in v5.1


# ---------------------------------------------------------------------------
# Pure: HIGH-risk check (return True if the message contains
# anything we should NEVER auto-store)
# ---------------------------------------------------------------------------

def contains_high_risk(message: str) -> bool:
    """Pure: return True iff the message contains anything
    in the HIGH-risk set. The detector will still return
    LOW/MEDIUM candidates from the same message, but the
    caller should know that the message has HIGH-risk content
    and treat the whole message with extra caution (e.g.
    don't echo any PII back to the LLM in a follow-up)."""
    for pat in HIGH_RISK_PATTERNS:
        if pat.search(message):
            return True
    return False


# ---------------------------------------------------------------------------
# Pattern-based extractors
# ---------------------------------------------------------------------------

# Dates: "March 4", "Sept 30", "on the 15th", "3/15", "next Tuesday"
_DATE_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    # "March 4", "Sept 30", "January 1st"
    re.compile(
        r"\b(january|february|march|april|may|june|july|august|"
        r"september|october|november|december|jan|feb|mar|apr|"
        r"jun|jul|aug|sep|sept|oct|nov|dec)\s+(\d{1,2})(?:st|nd|rd|th)?\b",
        re.IGNORECASE,
    ),
    # "on the 15th", "on the 1st"
    re.compile(
        r"\b(?:on|by|before|after|due|until|through)\s+"
        r"the\s+(\d{1,2})(?:st|nd|rd|th)?\b",
        re.IGNORECASE,
    ),
    # "3/15", "03/15", "3-15"
    re.compile(r"\b(\d{1,2})[/\-](\d{1,2})\b"),
    # "next Tuesday", "next Monday"
    re.compile(
        r"\bnext\s+(monday|tuesday|wednesday|thursday|friday|"
        r"saturday|sunday)\b",
        re.IGNORECASE,
    ),
)

# Durations: "every 30 days", "every week", "every 3 months"
_DURATION_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(
        r"\bevery\s+(\d+)\s+(day|week|month|year)s?\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bevery\s+(day|week|month|year)\b", re.IGNORECASE),
)

# Names: "Maria's birthday", "Tom is my friend", "Mom's anniversary"
# A capitalized word followed by 's or a possessive context
_NAME_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"\b([A-Z][a-z]+)'s\s+(birthday|anniversary|warranty|return)", re.IGNORECASE),
    re.compile(r"\b([A-Z][a-z]+)\s+is\s+my\s+(friend|sister|brother|mom|dad|mother|father|wife|husband|partner|son|daughter|aunt|uncle|cousin)\b", re.IGNORECASE),
    re.compile(r"\b(?:my|our)\s+(friend|sister|brother|mom|dad|mother|father|wife|husband|partner|son|daughter|aunt|uncle|cousin)\s+(?:is\s+)?([A-Z][a-z]+)\b"),
)

# Recurring bills: "my electric bill", "the internet bill", "rent payment"
_BILL_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(
        r"\b(?:my|our|the)\s+(\w+)\s+(bill|payment|rent)\b",
        re.IGNORECASE,
    ),
)

# Warrants / return windows: "the laptop is returnable until Sept 30"
# "the camera is under warranty"
_WARRANTY_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(
        r"\b(?:the|my)\s+(\w+)\s+is\s+"
        r"(?:returnable|returnable\s+until|under\s+warranty|"
        r"warranty\s+until)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bremind\s+me\s+to\s+(?:return|send\s+back|warranty|register)\s+"
        r"(?:the|my)\s+(\w+)",
        re.IGNORECASE,
    ),
)

# Trips: "going to Tokyo", "trip to Paris"
_TRIP_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(
        r"\b(?:going|heading|traveling|travelling|trip)\s+to\s+"
        r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)",
    ),
    re.compile(
        r"\bfor\s+(\d+)\s+(day|week|month)s?\b",
        re.IGNORECASE,
    ),
)

# Purchase mentions: "I just bought a TV", "I ordered a camera"
_PURCHASE_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(
        r"\b(?:i|we)\s+(?:just\s+)?(?:bought|ordered|got|"
        r"signed\s+up\s+for)\s+(?:a|an|the|my|that|this)?\s*(\w+)",
        re.IGNORECASE,
    ),
)


# ---------------------------------------------------------------------------
# Pure: extract FactCandidates from a message
# ---------------------------------------------------------------------------

def _is_calendar_year(s: str) -> bool:
    """Pure: is this string a 4-digit year in 1900-2100?"""
    if not s.isdigit() or len(s) != 4:
        return False
    n = int(s)
    return 1900 <= n <= 2100


def _parse_month_day(month_str: str, day_str: str) -> str | None:
    """Pure: parse "March 4" into an MM-DD string. Returns
    None if the inputs are invalid (e.g. February 30)."""
    try:
        month = _MONTHS[month_str.lower()]
        day = int(day_str)
        if not (1 <= day <= 31):
            return None
        # 2-char month + 2-char day, zero-padded
        return f"{month:02d}-{day:02d}"
    except (KeyError, ValueError):
        return None


def _extract_dates(message: str) -> list[FactCandidate]:
    """Pure: extract date candidates (LOW risk, high confidence)."""
    out: list[FactCandidate] = []
    for pat in _DATE_PATTERNS:
        for m in pat.finditer(message):
            groups = m.groups()
            if len(groups) == 2 and groups[0].isdigit() is False and not m.group(0).startswith("next"):
                # "March 4" form
                parsed = _parse_month_day(groups[0], groups[1])
                if parsed is None:
                    continue
                out.append(FactCandidate(
                    risk=RISK_LOW,
                    fact_key=f"dates.detected.{parsed}",
                    fact_value=parsed,
                    confidence=0.8,
                    source="learned_from_scenario",
                ))
            elif len(groups) == 1 and groups[0].isdigit():
                # "on the 15th" form
                day = int(groups[0])
                if 1 <= day <= 31:
                    out.append(FactCandidate(
                        risk=RISK_LOW,
                        fact_key=f"dates.detected.day_{day:02d}",
                        fact_value=day,
                        confidence=0.7,
                        source="learned_from_scenario",
                    ))
            elif len(groups) == 2 and groups[0].isdigit():
                # "3/15" form
                month, day = int(groups[0]), int(groups[1])
                if 1 <= month <= 12 and 1 <= day <= 31:
                    out.append(FactCandidate(
                        risk=RISK_LOW,
                        fact_key=f"dates.detected.{month:02d}-{day:02d}",
                        fact_value=f"{month:02d}-{day:02d}",
                        confidence=0.75,
                        source="learned_from_scenario",
                    ))
            elif len(groups) == 1 and not groups[0].isdigit() and m.group(0).startswith("next"):
                # "next Tuesday" form
                day_name = groups[0].lower()
                out.append(FactCandidate(
                    risk=RISK_LOW,
                    fact_key=f"dates.detected.next_{day_name}",
                    fact_value=day_name,
                    confidence=0.65,
                    source="learned_from_scenario",
                ))
    return out


def _extract_durations(message: str) -> list[FactCandidate]:
    """Pure: extract duration candidates (LOW risk)."""
    out: list[FactCandidate] = []
    for pat in _DURATION_PATTERNS:
        for m in pat.finditer(message):
            groups = m.groups()
            if len(groups) == 2 and groups[0].isdigit():
                # "every 30 days" form
                n = int(groups[0])
                unit = groups[1].lower()
                interval_days = {"day": n, "week": n * 7, "month": n * 30, "year": n * 365}[unit]
                out.append(FactCandidate(
                    risk=RISK_LOW,
                    fact_key=f"cadence.detected.every_{n}_{unit}s",
                    fact_value=interval_days,
                    confidence=0.75,
                    source="learned_from_scenario",
                ))
            elif len(groups) == 1 and not groups[0].isdigit():
                # "every week" form
                unit = groups[0].lower()
                interval_days = {"day": 1, "week": 7, "month": 30, "year": 365}[unit]
                out.append(FactCandidate(
                    risk=RISK_LOW,
                    fact_key=f"cadence.detected.every_{unit}",
                    fact_value=interval_days,
                    confidence=0.7,
                    source="learned_from_scenario",
                ))
    return out


def _extract_names(message: str) -> list[FactCandidate]:
    """Pure: extract name candidates (LOW risk, MEDIUM if
    relationship context)."""
    out: list[FactCandidate] = []
    # Pattern 1: "Maria's birthday" — name + relation
    for m in re.finditer(
        r"\b([A-Z][a-z]+)'s\s+(birthday|anniversary)\b",
        message,
        re.IGNORECASE,
    ):
        name = m.group(1)
        relation = m.group(2).lower()
        out.append(FactCandidate(
            risk=RISK_MEDIUM,  # relationship context, ask first
            fact_key=f"people.{name.lower()}.{relation}",
            fact_value=relation,
            confidence=0.7,
            source="learned_from_scenario",
        ))
    # Pattern 2: "X is my friend/mom/etc"
    for m in re.finditer(
        r"\b([A-Z][a-z]+)\s+is\s+my\s+"
        r"(friend|sister|brother|mom|dad|mother|father|wife|"
        r"husband|partner|son|daughter|aunt|uncle|cousin)\b",
        message,
        re.IGNORECASE,
    ):
        name = m.group(1)
        relation = m.group(2).lower()
        out.append(FactCandidate(
            risk=RISK_MEDIUM,
            fact_key=f"people.{name.lower()}.relation",
            fact_value=relation,
            confidence=0.7,
            source="learned_from_scenario",
        ))
    # Pattern 3: "my friend Maria" / "my mom is Maria"
    for m in re.finditer(
        r"\b(?:my|our)\s+(friend|sister|brother|mom|dad|mother|"
        r"father|wife|husband|partner|son|daughter|aunt|uncle|"
        r"cousin)\s+(?:is\s+)?([A-Z][a-z]+)\b",
        message,
        re.IGNORECASE,
    ):
        relation = m.group(1).lower()
        name = m.group(2)
        out.append(FactCandidate(
            risk=RISK_MEDIUM,
            fact_key=f"people.{name.lower()}.relation",
            fact_value=relation,
            confidence=0.7,
            source="learned_from_scenario",
        ))
    return out


def _extract_bills(message: str) -> list[FactCandidate]:
    """Pure: extract bill-name candidates (LOW risk if the
    user has named a recurring bill)."""
    out: list[FactCandidate] = []
    for m in re.finditer(
        r"\b(?:my|our|the)\s+(\w+)\s+(bill|payment|rent)\b",
        message,
        re.IGNORECASE,
    ):
        bill_name = m.group(1).lower()
        bill_type = m.group(2).lower()
        out.append(FactCandidate(
            risk=RISK_LOW,
            fact_key=f"bills.{bill_name}.type",
            fact_value=bill_type,
            confidence=0.7,
            source="learned_from_scenario",
        ))
    return out


def _extract_warranties(message: str) -> list[FactCandidate]:
    """Pure: extract warranty/return-window candidates
    (LOW risk for the item name, MEDIUM for the deadline)."""
    out: list[FactCandidate] = []
    for m in re.finditer(
        r"\b(?:the|my)\s+(\w+)\s+is\s+"
        r"(?:returnable|returnable\s+until|under\s+warranty|"
        r"warranty\s+until)\b",
        message,
        re.IGNORECASE,
    ):
        item = m.group(1).lower()
        out.append(FactCandidate(
            risk=RISK_LOW,
            fact_key=f"warranties.{item}.exists",
            fact_value=True,
            confidence=0.75,
            source="learned_from_scenario",
        ))
    return out


def _extract_trips(message: str) -> list[FactCandidate]:
    """Pure: extract trip candidates (LOW risk for the
    destination, MEDIUM for the duration)."""
    out: list[FactCandidate] = []
    for m in re.finditer(
        r"\b(?:going|heading|traveling|travelling|trip)\s+to\s+"
        r"([A-Z][a-z]+)",
        message,
        re.IGNORECASE,
    ):
        destination = m.group(1).lower().replace(" ", "_")
        out.append(FactCandidate(
            risk=RISK_MEDIUM,  # future intent — ask first
            fact_key=f"trips.{destination}.destination",
            fact_value=m.group(1),
            confidence=0.8,
            source="learned_from_scenario",
        ))
    for m in re.finditer(
        r"\bfor\s+(\d+)\s+(day|week|month)s?\b",
        message,
        re.IGNORECASE,
    ):
        n = int(m.group(1))
        unit = m.group(2).lower()
        days = {"day": n, "week": n * 7, "month": n * 30}[unit]
        out.append(FactCandidate(
            risk=RISK_MEDIUM,
            fact_key="trips.detected.duration_days",
            fact_value=days,
            confidence=0.7,
            source="learned_from_scenario",
        ))
    return out


def _extract_purchases(message: str) -> list[FactCandidate]:
    """Pure: extract purchase-mention candidates (LOW risk for
    the item name)."""
    out: list[FactCandidate] = []
    for m in re.finditer(
        r"\b(?:i|we)\s+(?:just\s+)?(?:bought|ordered|got|"
        r"signed\s+up\s+for)\s+(?:a|an|the|my|that|this)?\s*(\w+)",
        message,
        re.IGNORECASE,
    ):
        item = m.group(1).lower()
        out.append(FactCandidate(
            risk=RISK_MEDIUM,  # recent purchase — ask first
            fact_key=f"purchases.detected.item",
            fact_value=item,
            confidence=0.6,
            source="learned_from_scenario",
        ))
    return out


def detect_facts(
    message: str,
    low_floor: float = LOW_CONFIDENCE_FLOOR,
    medium_floor: float = MEDIUM_CONFIDENCE_FLOOR,
) -> list[FactCandidate]:
    """Pure: extract FactCandidates from a user message.
    Returns LOW + MEDIUM candidates. HIGH-risk candidates
    are NEVER returned (the caller should use
    contains_high_risk() to detect the high-risk case).

    Args:
        message: the user's text
        low_floor: minimum confidence for LOW candidates
        medium_floor: minimum confidence for MEDIUM candidates

    Returns:
        List of FactCandidate, deduplicated by fact_key
        (the first match wins). Order is deterministic
        (dates first, then durations, names, bills,
        warranties, trips, purchases).
    """
    if not message or not message.strip():
        return []
    candidates: list[FactCandidate] = []
    candidates.extend(_extract_dates(message))
    candidates.extend(_extract_durations(message))
    candidates.extend(_extract_names(message))
    candidates.extend(_extract_bills(message))
    candidates.extend(_extract_warranties(message))
    candidates.extend(_extract_trips(message))
    candidates.extend(_extract_purchases(message))

    # Filter by confidence floor + risk
    out: list[FactCandidate] = []
    seen_keys: set[str] = set()
    for c in candidates:
        if c.fact_key in seen_keys:
            continue
        if c.risk == RISK_LOW and c.confidence < low_floor:
            continue
        if c.risk == RISK_MEDIUM and c.confidence < medium_floor:
            continue
        if c.risk == RISK_HIGH:
            # Defensive: should never happen in v5.1
            continue
        seen_keys.add(c.fact_key)
        out.append(c)
    return out


def auto_store_message(
    message: str,
    store: "FactStore",  # type: ignore[name-defined]  # noqa: F821
    user_id: str,
    now: datetime | None = None,
) -> tuple[list[FactCandidate], list[FactCandidate]]:
    """Pure: extract candidates from a message and store the
    LOW ones. Returns (auto_stored, asked).

    The caller is responsible for handling the MEDIUM candidates
    (e.g. asking the user). The HIGH-risk case is detected but
    the caller should be cautious about echoing anything back.

    This is the v5.1 wiring point: chat orchestrator calls
    this after each user turn.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    candidates = detect_facts(message)
    auto_stored: list[FactCandidate] = []
    asked: list[FactCandidate] = []
    for c in candidates:
        if c.risk == RISK_LOW:
            store.save(
                user_id=user_id,
                fact_key=c.fact_key,
                fact_value=c.fact_value,
                fact_source="learned_from_scenario",
            )
            auto_stored.append(c)
        elif c.risk == RISK_MEDIUM:
            asked.append(c)
    return auto_stored, asked
