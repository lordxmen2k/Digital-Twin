"""The last extraction defect: the model resolves "last March" to 2023.

Measured:
  shipped 6-key prompt, role-play model   -> 1/5, and usually "[]"
  4-key light prompt,  role-play model   -> 3/5
  4-key light prompt,  utility 7B model  -> 4/5

The remaining defect is the date. The shipped prompt only explains how
to resolve "today" and "yesterday" -- it says nothing about a month
name ("last March"), and the role-play model resolves that to 2023
instead of 2026. The 7B gets it right on its own.

This tests explicit month-resolution rules. It also adds date-bearing
cases, because a date rule that is only tested on one input is not a
rule.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_extraction_dates.py"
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
TODAY = "2026-12-03"
YEAR = "2026"

CASES = [
    ("I love pineapple pizza and I'm allergic to shellfish", 2, None),
    ("my daughter's name is Lily, she's 7", 2, None),
    ("I moved to Seattle last March", 1, "2026-03"),
    ("I saw a great band last night at The Fillmore", 1, "2026-12-02"),
    ("I started a new job today", 1, "2026-12-03"),
    ("hey what's up", 0, None),
]

BLOCK = """If there is nothing worth remembering, output an empty array: []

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
- "event_date": if is_episodic is true, the date in YYYY-MM-DD form, otherwise
  null. Today is {today}. Resolve dates like this:
    "today" / "just now" / "this morning" -> {today}
    "yesterday" / "last night" -> {yesterday}
    "last <Month>" -> that month of {year}, for example "last March" is
      {march}, NOT an earlier year
    "<N> days ago" -> {today} minus N days
    If the exact day is unknown, use the first day of that month.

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


def to_block(prompt: str) -> str:
    start = prompt.index("# Output format: JSON array of memories")
    end = prompt.index("If nothing is worth remembering, output: []") + len(
        "If nothing is worth remembering, output: []"
    )
    return prompt[:start] + BLOCK.format(
        today=TODAY, yesterday="2026-12-02", year=YEAR, march="2026-03-01"
    ) + prompt[end:]


async def main() -> int:
    client = OllamaClient()
    svc = PersonaService(client)
    captured: list[str] = []
    real_chat = client.chat

    async def spy(messages, **kwargs):
        captured.append(messages[0]["content"])
        return await real_chat(messages, **kwargs)

    client.chat = spy  # type: ignore[method-assign]
    for user_text, want, date in CASES:
        await svc.extract_memories_from_turn(
            db=None, user_id=None, user_text=user_text, twin_text="Thanks, noted.",
        )
    client.chat = real_chat  # type: ignore[method-assign]

    for label, model in (("ROLE-PLAY", RP_MODEL), ("UTILITY", UTILITY_MODEL)):
        print("=" * 70)
        print(f"{label} model={model}  temp=0.0  4-key + date rules")
        print("=" * 70)
        count_ok = 0
        date_ok = 0
        date_total = 0
        for (user_text, want, date), prompt in zip(CASES, captured):
            raw = await real_chat(
                messages=[{"role": "user", "content": to_block(prompt)}],
                temperature=0.0, max_tokens=400, model=model,
            )
            cleaned = strip_fences(raw)
            try:
                parsed = json.loads(cleaned)
                if not isinstance(parsed, list):
                    parsed = []
            except json.JSONDecodeError:
                print(f"  [UNPARSEABLE] want {want}  raw={raw[:80]!r}")
                continue
            n = len(parsed)
            count_ok += 1 if n == want else 0
            dates = [i.get("event_date") for i in parsed]
            if date:
                date_total += 1
                good = date in dates
                date_ok += 1 if good else 0
                mark = "PASS" if good else "FAIL"
                print(f"  [{mark}] date want {date} got {dates}   {user_text[:40]!r}")
            else:
                mark = "PASS" if n == want else "FAIL"
                print(f"  [{mark}] count want {want} got {n}   {user_text[:40]!r}")
            for item in parsed:
                print(f"        {json.dumps(item)[:140]}")
        print(f"  --> counts {count_ok}/{len(CASES)}   dates {date_ok}/{date_total}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
