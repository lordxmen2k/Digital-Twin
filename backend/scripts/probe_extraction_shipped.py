"""Verify the SHIPPED extraction path, not a copy of it.

Every earlier probe tested a prompt template defined inside the probe. This
one calls `PersonaService.extract_memories_from_turn` -- the function the
app actually uses -- so it exercises the real prompt, the real temperature,
the real JSON schema and the real parser.

Fourteen cases, five repetitions each, on both models. The case set
covers the four shapes that broke along the way:

  * facts about the user's people  (daughter, wife, son, son, dog, brother)
  * opinions                       (AI art, winter)
  * dated events                   (last March, last night)
  * plain facts and small talk     (pizza, cilantro, greetings)

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_extraction_shipped.py"
"""
from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.llm import OllamaClient  # noqa: E402
from app.services.persona import PersonaService  # noqa: E402

RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")
UTILITY_MODEL = os.environ.get("UTILITY_MODEL", "qwen2.5:7b-instruct-q4_K_M")
REPS = 5

# (user_text, min, max, expected event_date as YYYY-MM-DD or None)
CASES = [
    ("I love pineapple pizza and I'm allergic to shellfish", 2, 3, None),
    ("my daughter's name is Lily, she's 7", 1, 2, None),
    ("my wife Sarah is a nurse", 1, 2, None),
    ("my son Max is in 4th grade", 1, 2, None),
    ("my son Leo is in 4th grade", 1, 2, None),
    ("my dog Max is 3 years old", 1, 2, None),
    ("I think AI art is overrated", 1, 2, None),
    ("I think winter is the best season", 1, 2, None),
    ("I hate cilantro", 1, 2, None),
    ("my brother Dan plays guitar", 1, 2, None),
    ("I moved to Seattle last March", 1, 1, "2026-03-01"),
    ("I saw a great band last night at The Fillmore", 1, 1, None),
    ("hey what's up", 0, 0, None),
    ("lol that's hilarious", 0, 0, None),
]


async def main() -> int:
    client = OllamaClient()
    grand_ok = 0
    grand_total = 0

    for label, model in (("ROLE-PLAY", RP_MODEL), ("UTILITY", UTILITY_MODEL)):
        print("=" * 78)
        print(f"{label} model={model}   shipped extract_memories_from_turn()   {REPS} reps")
        print("=" * 78)
        client.utility_model = model
        svc = PersonaService(client)
        ok = 0
        total = 0
        for user_text, wmin, wmax, date in CASES:
            hits = 0
            dates_seen: set[str] = set()
            for _ in range(REPS):
                memories = await svc.extract_memories_from_turn(
                    db=None, user_id=None,
                    user_text=user_text, twin_text="Thanks, noted.",
                )
                n = len(memories)
                good = wmin <= n <= wmax
                if good and date:
                    got = [m["event_date"] for m in memories if m["event_date"]]
                    good = any(g.date().isoformat() == date for g in got)
                    if good:
                        dates_seen.add(date)
                hits += 1 if good else 0
                ok += 1 if good else 0
                total += 1
            flag = "" if hits == REPS else "   <-- FAILED"
            print(f"  {hits}/{REPS}  {user_text[:48]:50}{flag}")
        print(f"  --> {ok}/{total}")
        grand_ok += ok
        grand_total += total
        print()

    print("=" * 78)
    print(f"TOTAL {grand_ok}/{grand_total}")
    print("=" * 78)
    return 0 if grand_ok == grand_total else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
