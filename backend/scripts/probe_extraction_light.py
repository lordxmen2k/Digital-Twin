"""Can the role-play model extract memories with a LIGHTER schema?

Measured so far, on the shipped six-field schema:

  shipped prompt            -> deterministically "[]"          (0 facts)
  positive-last, temp 0.0   -> case 1: both facts, correct;
                               cases 2 and 3: "[]"

The model is a role-play fine-tune. A six-key JSON object with date
arithmetic is simply not its strength, and the memory system cannot
live with an extractor that returns nothing.

This tests a lighter schema -- content, category, is_episodic -- with
confidence, event_date and decay_rate derived in Python instead of
asked for. Fewer keys, no date arithmetic for the model to get wrong.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_extraction_light.py"
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.llm import OllamaClient  # noqa: E402
from app.services.persona import PersonaService  # noqa: E402

RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")
UTILITY_MODEL = os.environ.get("UTILITY_MODEL", "qwen2.5:7b-instruct-q4_K_M")

CASES = [
    ("I love pineapple pizza and I'm allergic to shellfish", 2),
    ("my daughter's name is Lily, she's 7", 2),
    ("I moved to Seattle last March", 1),
    ("hey what's up", 0),
]

OLD_BLOCK = """# Output format: JSON array of memories, each with:
- content: the fact (e.g. "User's dog is named Max", "User hates cilantro")
- category: one of: fact, preference, opinion, story, person, decision, event
- confidence: 0-1 (1=explicit, 0.5=implied)
- is_episodic: true if this is a DATED EVENT (e.g. "I went to the beach today",
  "Last weekend I tried that new restaurant", "Yesterday I met Pat for coffee").
  Set to FALSE for timeless facts ("I have a dog named Max", "I hate cilantro").
  Only set true if a date or time reference is clearly present.
- event_date: ISO 8601 date if is_episodic is true (e.g. "2026-09-06" for
  "today", "2026-09-04" for "the day before yesterday"). NULL otherwise.
  Use today's date ({today}) for
  "today" / "just now" / "this morning". Calculate "yesterday" accordingly.
- decay_rate: 0.0-2.0 if is_episodic, 0.0 otherwise.
  0.5 = memory loses half its weight over 60 days
  1.0 = loses half every 30 days (default for "happened recently" type events)
  2.0 = loses half every 15 days (for very transient stuff like "I'm tired today")
  0.0 = no decay (for semantic facts)

# Rules:
- Only extract things that are clearly about the user themselves
- Skip small talk and one-off remarks unless they are genuinely memorable
- Don't repeat things that would already be obvious
- Aim for 0-3 memories per turn; only extract if there's something genuinely new
- When in doubt about episodic vs semantic, default to semantic (is_episodic=false)

Output ONLY a JSON array. Example:
[{{"content": "User has a dog named Max", "category": "fact", "confidence": 0.95, "is_episodic": false, "event_date": null, "decay_rate": 0.0}}]
If nothing is worth remembering, output: []"""

NEW_BLOCK = """If there is nothing worth remembering, output an empty array: []

# Rules:
- Only extract things that are clearly about the user themselves
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new

# Output format: a JSON array. Each item has exactly three keys:
- "content": the fact, as a short sentence about the user
  (e.g. "User's dog is named Max")
- "category": one of: fact, preference, opinion, story, person, decision, event
- "is_episodic": true only if the fact is about a dated, time-bound event
  (something that happened at a particular time, like moving to a city or
  going to a concert). false for timeless facts.

Output ONLY a JSON array, for example:
[{{"content": "User has a dog named Max", "category": "fact", "is_episodic": false}}]"""


def strip_fences(raw: str) -> str:
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip().rstrip("`").strip()
    return raw


async def run(client, model, prompt, temp):
    raw = await client.chat(
        messages=[{"role": "user", "content": prompt}],
        temperature=temp, max_tokens=400, model=model,
    )
    cleaned = strip_fences(raw)
    try:
        parsed = json.loads(cleaned)
        if not isinstance(parsed, list):
            parsed = []
    except json.JSONDecodeError:
        return raw, None
    return raw, parsed


async def main() -> int:
    client = OllamaClient()
    svc = PersonaService(client)
    captured: list[str] = []
    real_chat = client.chat

    async def spy(messages, **kwargs):
        captured.append(messages[0]["content"])
        return await real_chat(messages, **kwargs)

    client.chat = spy  # type: ignore[method-assign]
    for user_text, want in CASES:
        await svc.extract_memories_from_turn(
            db=None, user_id=None, user_text=user_text,
            twin_text="Thanks, noted.",
        )
    client.chat = real_chat  # type: ignore[method-assign]

    for label, model, temp in (
        ("LIGHT / role-play", RP_MODEL, 0.0),
        ("LIGHT / role-play", RP_MODEL, 0.3),
        ("LIGHT / utility", UTILITY_MODEL, 0.0),
    ):
        print("=" * 70)
        print(f"{label}  temp={temp}")
        print("=" * 70)
        exact = 0
        for (user_text, want), prompt in zip(CASES, captured):
            light = prompt
            # Replace the schema block. The date line has the current
            # date in it, so match it loosely.
            start = light.index("# Output format: JSON array of memories")
            end = light.index("If nothing is worth remembering, output: []") + len(
                "If nothing is worth remembering, output: []"
            )
            light = light[:start] + NEW_BLOCK + light[end:]
            raw, parsed = await run(client, model, light, temp)
            if parsed is None:
                print(f"  [UNPARSEABLE] want {want}  raw={raw[:90]!r}")
                continue
            n = len(parsed)
            ok = n == want
            exact += 1 if ok else 0
            print(f"  [{'PASS' if ok else 'FAIL'}] want {want} got {n}")
            for item in parsed:
                print(f"        {json.dumps(item)[:120]}")
        print(f"  --> {exact}/{len(CASES)}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
