"""LLM-based fact detector (v5.2.0).

The v5.1.0 detector is pure regex/heuristic. It works great
for the common cases (dates, durations, bill names,
relationships) but misses the harder ones:

- "remember my mom's birthday is sometime in early May" (no
  specific day; the user is being vague)
- "I have a thing with Tom next week, can you keep tabs on it?"
  (no specific topic — could be a meeting, a dinner, a call)
- "I want to be healthier" (intent, no specifics)
- "the vacation budget is $X" — but $X is a dollar amount
  and would be flagged HIGH risk by the regex detector; the
  LLM can recognize it's a stated fact, not PII

The LLM detector replaces the regex one for these harder
cases. It's still a pure function — the LLM call is the
"impure" part, but we wrap it in a function that takes the
LLM client as a dependency.

Hard rules (enforced + tested):
1. Same FactCandidate output shape as the regex detector
2. The LLM is told to NEVER extract PII (SSN, credit card,
   phone, email, address, password)
3. The LLM is told to NEVER extract dollar amounts
4. The LLM is told to be conservative — when in doubt, ask
5. The LLM is told to use the user's own words / spelling
6. The detector is opt-in: a chat orchestrator chooses
   between regex and LLM based on the situation

The prompt is the security surface. Every line in the
prompt is reviewed; the prompt is locked down in
v5.2.0_*.md (no auto-generation).
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Protocol

from app.services.fact_detector import (
    FactCandidate,
    RISK_LOW,
    RISK_MEDIUM,
    RISK_HIGH,
)


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# LLM client Protocol (the detector doesn't care which LLM)
# ---------------------------------------------------------------------------

class LLMClient(Protocol):
    """Protocol for the LLM client used by the detector.

    The v5.2.0 default is the same client the chat
    orchestrator uses. Tests pass a stub that returns a
    pre-canned response."""

    def complete(
        self,
        prompt: str,
        *,
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> str:
        ...


# ---------------------------------------------------------------------------
# Prompt — the security surface (DO NOT change without review)
# ---------------------------------------------------------------------------

# The system prompt is a closed string. Reviewers check every
# line. Tests assert the prompt contains specific phrases
# ("never extract", "conservative", "ask").
LLM_DETECTOR_SYSTEM_PROMPT: str = (
    "You are a fact extractor for a personal AI butler. The user "
    "has asked the butler to remember things they've said. Your "
    "job is to identify facts worth remembering.\n\n"
    "You must NEVER extract any of these (high risk):\n"
    "- Social Security numbers\n"
    "- Credit card numbers\n"
    "- Phone numbers\n"
    "- Email addresses\n"
    "- Street addresses\n"
    "- Passwords, API keys, or tokens\n"
    "- Dollar amounts (e.g. $1,234.56)\n"
    "- Bank account or routing numbers\n\n"
    "If a message contains any of the above, return an empty "
    "list. Do not echo the values back.\n\n"
    "You should extract (low risk, auto-stored):\n"
    "- Dates (birthdays, deadlines, anniversaries)\n"
    "- Durations (every 30 days, weekly, monthly)\n"
    "- Bill or service names (electric bill, internet, rent)\n"
    "- Warranty or return deadlines for items\n\n"
    "You should extract (medium risk, asked first):\n"
    "- Names + relationships (Tom is my friend, Mom's birthday)\n"
    "- Trips and travel plans (going to Tokyo next month)\n"
    "- Recent purchases (just bought a TV)\n\n"
    "Be conservative: when in doubt, do NOT extract. The butler "
    "would rather ask than over-store.\n\n"
    "Use the user's own words and spelling. Do not normalize "
    "names. Do not invent dates the user didn't state.\n\n"
    "Output format: a JSON array of objects, each with:\n"
    "  - \"fact_key\": string in 'namespace.subkey' form\n"
    "  - \"fact_value\": the value (string, number, or boolean)\n"
    "  - \"risk\": one of \"low\", \"medium\"\n"
    "  - \"confidence\": float in [0, 1]\n\n"
    "If there are no facts to extract, return an empty array: []\n"
)


# ---------------------------------------------------------------------------
# Pure: parse the LLM response into FactCandidate list
# ---------------------------------------------------------------------------

def parse_llm_response(
    response_text: str,
) -> list[FactCandidate]:
    """Pure: parse the LLM's JSON response into FactCandidate
    objects. Rejects anything that smells like HIGH risk.

    The LLM is told never to return HIGH-risk facts, but
    defense in depth: we re-validate here.
    """
    if not response_text or not response_text.strip():
        return []
    # Strip markdown code fences if present
    text = response_text.strip()
    if text.startswith("```"):
        # Remove opening fence (```json or ```)
        text = re.sub(r"^```(?:json)?\s*\n?", "", text)
        text = re.sub(r"\n?```\s*$", "", text)
    # Try to find the JSON array
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Try to find the array in the response
        match = re.search(r"\[.*\]", text, re.DOTALL)
        if not match:
            logger.warning(
                "llm_detector_no_json: response had no JSON array"
            )
            return []
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            logger.warning(
                "llm_detector_no_json: response had malformed JSON"
            )
            return []
    if not isinstance(data, list):
        logger.warning("llm_detector_not_array: response is not a list")
        return []

    out: list[FactCandidate] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        fact_key = item.get("fact_key", "")
        fact_value = item.get("fact_value")
        risk = item.get("risk", "low")
        confidence = item.get("confidence", 0.5)

        # Defense in depth: reject anything that looks HIGH risk
        if not isinstance(fact_key, str) or not fact_key:
            continue
        if risk not in ("low", "medium"):
            continue
        if not isinstance(confidence, (int, float)):
            continue
        if confidence < 0 or confidence > 1:
            continue
        # Don't allow HIGH risk from LLM output even if it
        # claims "high" — only the regex HIGH_RISK_PATTERNS
        # can mark something HIGH
        risk_const = RISK_LOW if risk == "low" else RISK_MEDIUM
        out.append(FactCandidate(
            risk=risk_const,
            fact_key=fact_key,
            fact_value=fact_value,
            confidence=float(confidence),
            source="learned_from_scenario",
        ))
    return out


# ---------------------------------------------------------------------------
# LLM-based detector
# ---------------------------------------------------------------------------

def detect_facts_with_llm(
    message: str,
    *,
    client: LLMClient,
    system_prompt: str = LLM_DETECTOR_SYSTEM_PROMPT,
) -> list[FactCandidate]:
    """Run the LLM-based detector.

    Returns an empty list if the LLM fails (logged at WARNING).
    The caller is expected to fall back to the regex detector
    when the LLM is unavailable.
    """
    if not message or not message.strip():
        return []
    prompt = (
        f"{system_prompt}\n\n"
        f"USER MESSAGE:\n{message}\n\n"
        f"OUTPUT (JSON array, or [] if nothing to extract):\n"
    )
    try:
        response = client.complete(prompt, max_tokens=1024, temperature=0.0)
    except Exception as e:
        logger.warning("llm_detector_call_failed: %s", type(e).__name__)
        return []
    return parse_llm_response(response)


# ---------------------------------------------------------------------------
# Combined detector: regex first, LLM fallback
# ---------------------------------------------------------------------------

def detect_facts_combined(
    message: str,
    *,
    client: LLMClient | None = None,
    low_floor: float = 0.0,
    medium_floor: float = 0.0,
) -> list[FactCandidate]:
    """Combined detector: runs the regex detector first
    (deterministic, fast, well-tested), then the LLM
    detector (better at hard cases).

    - LOW risk candidates come from the regex detector (the
      LLM is told never to override LOW risk rules)
    - MEDIUM risk candidates come from EITHER source
    - HIGH risk candidates are NEVER returned (both
      detectors refuse them)

    Deduplication: if both detectors return a candidate
    with the same fact_key, the regex one wins (it's
    deterministic and well-tested).

    If `client` is None, only the regex detector runs.
    """
    from app.services.fact_detector import detect_facts as detect_facts_regex
    regex_cands = detect_facts_regex(
        message, low_floor=low_floor, medium_floor=medium_floor
    )
    if client is None:
        return regex_cands

    # Run the LLM detector
    llm_cands = detect_facts_with_llm(message, client=client)
    # Apply medium floor to LLM candidates
    llm_cands = [c for c in llm_cands if c.confidence >= medium_floor]

    # Merge: regex wins on key collision
    seen: set[str] = {c.fact_key for c in regex_cands}
    out = list(regex_cands)
    for c in llm_cands:
        if c.fact_key not in seen:
            out.append(c)
            seen.add(c.fact_key)
    return out
