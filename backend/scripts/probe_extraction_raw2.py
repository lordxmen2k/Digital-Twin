"""Raw replies and near-neighbour variants for the two inputs the 12B blanks on.

Measured (probe_extraction_ship.py), role-play model, temp 0.0, best prompt:

    "my son Max is in 4th grade"   -> []   5/5
    "I think AI art is overrated"  -> []   5/5
    "my daughter's name is Lily"   -> fine 5/5
    "my wife Sarah is a nurse"     -> fine 5/5

The failures are deterministic, so a retry cannot help. This prints the
RAW reply for every case, and then runs near-neighbour variants of the
two failures to find what actually triggers the blank:

  "my son Leo is in 4th grade"   -- is it the name "Max"?
  "my son Max is in 5th grade"   -- is it the grade?
  "my son Max plays soccer"     -- is it the predicate?
  "I think modern art is overrated" -- is it "AI"?
  "AI art is overrated"         -- is it "I think"?
  "I find AI art overrated"     -- is it the phrasing?

It also compares the JSON ask against a plain "one fact per line" ask,
because prose is what a role-play model is actually good at, and the
structured-output schema only guarantees the SHAPE of the answer, not
that it contains anything.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_extraction_raw2.py"
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")
UTILITY_MODEL = os.environ.get("UTILITY_MODEL", "qwen2.5:7b-instruct-q4_K_M")
OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")

TODAY = "2026-12-03"
YESTERDAY = "2026-12-02"

RULES = """# Rules:
- Only extract things that are clearly about the user themselves
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new"""

OUTPUT_FORMAT = """# Output format: a JSON array. Each item has exactly four keys:
- "content": the fact, as a short sentence about the user
  (e.g. "User's dog is named Max")
- "category": one of: fact, preference, opinion, story, person, decision, event
- "is_episodic": true only if the fact is about a dated, time-bound event
  (something that happened at a particular time, like moving to a city or
  seeing a band). false for timeless facts.
- "event_date": if is_episodic is true, the date in YYYY-MM-DD form, otherwise
  null. Today is {today}. Resolve dates like this:
    "today" / "just now" / "this morning" -> {today}
    "yesterday" / "last night" -> {yesterday}
    "last <Month>" -> that month of {year}, for example "last March" is
      {march}, NOT an earlier year
    "<N> days ago" -> {today} minus N days
    If the exact day is unknown, use the first day of that month."""

EXAMPLE = """Output ONLY a JSON array, for example:
[{"content": "User has a dog named Max", "category": "fact", "is_episodic": false, "event_date": null}]"""

LINES_EXAMPLE = """Example:
User loves pineapple pizza
User is allergic to shellfish"""

SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "content": {"type": "string"},
            "category": {"type": "string"},
            "is_episodic": {"type": "boolean"},
            "event_date": {"type": ["string", "null"]},
        },
        "required": ["content", "category", "is_episodic", "event_date"],
    },
}


def json_prompt(user_text: str) -> str:
    fmt = OUTPUT_FORMAT.format(
        today=TODAY, yesterday=YESTERDAY, year="2026", march="2026-03-01"
    )
    return "\n".join(
        [
            "Extract facts about the user from this conversation turn.",
            "",
            "# User said:",
            user_text,
            "",
            "# Twin replied (for context, ignore for extraction):",
            "Thanks, noted.",
            "",
            "If there is nothing worth remembering, output an empty array: []",
            "",
            fmt,
            "",
            RULES,
            "",
            EXAMPLE,
        ]
    )


def lines_prompt(user_text: str) -> str:
    return "\n".join(
        [
            "List the facts the user stated about themselves and their life.",
            "",
            "# User said:",
            user_text,
            "",
            "# Twin replied (for context, ignore for extraction):",
            "Thanks, noted.",
            "",
            "Write one fact per line, each line a short sentence starting with"
            " 'User'. If the user stated nothing worth remembering, write"
            " nothing at all.",
            "",
            LINES_EXAMPLE,
        ]
    )


async def chat(client: httpx.AsyncClient, model: str, prompt: str, temp: float = 0.0) -> str:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": temp, "num_predict": 400},
    }
    r = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
    r.raise_for_status()
    return r.json().get("message", {}).get("content", "")


async def main() -> int:
    cases = [
        "I love pineapple pizza and I'm allergic to shellfish",
        "my daughter's name is Lily, she's 7",
        "my wife Sarah is a nurse",
        "my son Max is in 4th grade",
        "I think AI art is overrated",
        "I moved to Seattle last March",
        "hey what's up",
    ]
    neighbours = [
        "my son Leo is in 4th grade",
        "my son Max is in 5th grade",
        "my son Max plays soccer",
        "I think modern art is overrated",
        "AI art is overrated",
        "I find AI art overrated",
        "my wife Sarah is a nurse",
    ]

    async with httpx.AsyncClient(timeout=300.0) as client:
        print("=" * 78)
        print("PART A -- raw replies, role-play model, JSON ask, temp 0.0")
        print("=" * 78)
        for c in cases:
            raw = await chat(client, RP_MODEL, json_prompt(c))
            print(f"\n  INPUT: {c!r}")
            print(f"  RAW:   {raw!r}")

        print()
        print("=" * 78)
        print("PART B -- near-neighbour variants, role-play model")
        print("=" * 78)
        for c in neighbours:
            raw = await chat(client, RP_MODEL, json_prompt(c))
            n = 0
            try:
                parsed = json.loads(raw.strip())
                n = len(parsed) if isinstance(parsed, list) else -1
            except Exception:  # noqa: BLE001
                n = -1
            print(f"\n  INPUT: {c!r}")
            print(f"  n={n}  RAW: {raw[:220]!r}")

        print()
        print("=" * 78)
        print("PART C -- plain 'one fact per line' ask vs the JSON ask")
        print("=" * 78)
        for label, model in (("ROLE-PLAY", RP_MODEL), ("UTILITY", UTILITY_MODEL)):
            for c in cases:
                raw = await chat(client, model, lines_prompt(c))
                lines = [ln.strip() for ln in raw.strip().splitlines() if ln.strip()]
                print(f"  {label:10} {c[:44]!r:48} lines={len(lines)}  {lines[:3]}")

        print()
        print("=" * 78)
        print("PART D -- schema mode, does it ever emit a non-empty array?")
        print("=" * 78)
        for c in cases:
            payload = {
                "model": RP_MODEL,
                "messages": [{"role": "user", "content": json_prompt(c)}],
                "stream": False,
                "options": {"temperature": 0.0, "num_predict": 400},
                "format": SCHEMA,
            }
            r = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
            r.raise_for_status()
            raw = r.json().get("message", {}).get("content", "")
            print(f"  {c[:44]!r:48} RAW: {raw[:200]!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
