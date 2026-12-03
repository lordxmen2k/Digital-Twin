"""The final extraction-prompt candidate: four keys, date kept.

The three-key LIGHT schema scored 3/4 on the role-play model (up from
0/4 for the shipped six-key prompt), but dropping event_date made the
model guess the year ("March 2023" instead of 2026).

This tests a four-key schema -- content, category, is_episodic,
event_date -- with today's date still supplied, and compares it against
the shipped prompt on the same inputs.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_extraction_final.py"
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
    ("I saw a great band last night at The Fillmore", 1),
    ("hey what's up", 0),
]

NEW_BLOCK = """If there is nothing worth remembering, output an empty array: []

# Rules:
- Only extract things that are clearly about the user themselves
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new

# Output format: a JSON array. Each item has exactly four keys:
- "content": the fact, as a short sentence about the user
  (e.g. "User's dog is named Max")
- "category": one of: fact, preference, opinion, story, person, decision, event
- "is_episodic": true only if the fact is about a dated, time-bound event
  (something that happened at a particular time, like moving to a city or
  seeing a band). false for timeless facts.
- "event_date": if is_episodic is true, the date in YYYY-MM-DD form. Use
  {today} for "today" / "just now" / "this morning", and the day before
  for "yesterday". Use null otherwise.

Output ONLY a JSON array, for example:
[{{"content": "User has a dog named Max", "category": "fact", "is_episodic": false, "event_date": null}}]"""


def strip_fences(raw: str) -> str:
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip().rstrip("`").strip()
    return raw


def to_light(prompt: str, today: str) -> str:
    start = prompt.index("# Output format: JSON array of memories")
    end = prompt.index("If nothing is worth remembering, output: []") + len(
        "If nothing is worth remembering, output: []"
    )
    return prompt[:start] + NEW_BLOCK.format(today=today) + prompt[end:]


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
            db=None, user_id=None, user_text=user_text, twin_text="Thanks, noted.",
        )
    client.chat = real_chat  # type: ignore[method-assign]

    today = "2026-12-03"
    for label, model, temp, transform in (
        ("SHIPPED 6-key", RP_MODEL, 0.0, lambda p: p),
        ("4-key light  ", RP_MODEL, 0.0, lambda p: to_light(p, today)),
        ("4-key light  ", RP_MODEL, 0.3, lambda p: to_light(p, today)),
        ("4-key light  ", UTILITY_MODEL, 0.0, lambda p: to_light(p, today)),
    ):
        print("=" * 70)
        print(f"{label}  model={model}  temp={temp}")
        print("=" * 70)
        exact = 0
        for (user_text, want), prompt in zip(CASES, captured):
            raw, parsed = await run(client, model, transform(prompt), temp)
            if parsed is None:
                print(f"  [UNPARSEABLE] want {want}  raw={raw[:90]!r}")
                continue
            n = len(parsed)
            ok = n == want
            exact += 1 if ok else 0
            print(f"  [{'PASS' if ok else 'FAIL'}] want {want} got {n}   {user_text[:46]!r}")
            for item in parsed:
                print(f"        {json.dumps(item)[:130]}")
        print(f"  --> {exact}/{len(CASES)}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
