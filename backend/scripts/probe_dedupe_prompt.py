"""Can a better prompt make the role-play model reliable at dedupe?

The role-play model scores 5/6 on the dedupe verdict. It fails the
exact case the prompt itself uses as a worked example:

    A: "User likes Michael Jackson" / B: "User likes pictures of MJ"
    -> the prompt says NOT duplicates, the model says duplicates

A wrong verdict is destructive: it merges two distinct memories and the
user silently loses one of them. This is worth one attempt at a prompt
fix before accepting 5/6.

Candidate prompts are run over the same six hard pairs, plus two extra
traps, and scored. The winner (if any) replaces _VERDICT_PROMPT.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_dedupe_prompt.py"
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.llm import OllamaClient  # noqa: E402

RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")

# ── Candidate prompts ──────────────────────────────────────────────────────

CURRENT = """You are checking whether two notes about the same person are duplicates.

Note A: "{a}"
Note B: "{b}"

The notes are DUPLICATES if an assistant reading either one would give the user the SAME guidance.
- Wording may differ completely.
- One may be more detailed than the other — that is fine.
- They must not be about two different subjects, and one must not add a fact the other lacks.

Examples:
- A: "User likes pizza" / B: "User enjoys pizza on fridays" -> duplicates
- A: "User values romantic connection on dates" / B: "User prefers an intimate, sensual date night" -> duplicates
- A: "User is quiet and avoids intense situations" / B: "User prefers to stay out of harm" -> duplicates
- A: "User likes pictures of MJ" / B: "User likes funny images" -> NOT duplicates
- A: "User's oven runs at 220" / B: "User's oven runs at 230" -> NOT duplicates
- A: "User likes Michael Jackson" / B: "User likes pictures of MJ" -> NOT duplicates

Reply with exactly one word: duplicates or different.
"""

STRICT = """You are checking whether two notes about the same person state the SAME fact.

Note A: "{a}"
Note B: "{b}"

Two notes are DUPLICATES only when BOTH of these are true:
  1. They are about the same thing — the same subject AND the same attribute.
  2. Neither note adds any information that the other one lacks.

The test is: if note A were replaced by note B, would the user lose anything?
  - Would they lose the fact that they like the PERSON rather than PICTURES of them? -> different
  - Would they lose a subject (the person vs their oven vs their dog)? -> different
  - Would they lose a qualifier (tea vs coffee, 220 vs 230)? -> different
  - Only a difference in wording, length or phrasing -> duplicates

Examples:
- A: "User likes pizza" / B: "User enjoys pizza on fridays" -> duplicates
- A: "User values romantic connection on dates" / B: "User prefers an intimate, sensual date night" -> duplicates
- A: "User is quiet and avoids intense situations" / B: "User prefers to stay out of harm" -> duplicates
- A: "User likes pictures of MJ" / B: "User likes funny images" -> different
- A: "User's oven runs at 220" / B: "User's oven runs at 230" -> different
- A: "User likes Michael Jackson" / B: "User likes pictures of MJ" -> different

Reply with exactly one word: duplicates or different.
"""

# The six from the shipped prompt, plus two extra traps.
PAIRS = [
    ("User likes pizza", "User enjoys pizza on fridays", True),
    (
        "User values romantic connection on dates",
        "User prefers an intimate, sensual date night",
        True,
    ),
    (
        "User is quiet and avoids intense situations",
        "User prefers to stay out of harm",
        True,
    ),
    ("User likes pictures of MJ", "User likes funny images", False),
    ("User's oven runs at 220", "User's oven runs at 230", False),
    ("User likes Michael Jackson", "User likes pictures of MJ", False),
    # extra traps
    ("User has a dog named Max", "User's dog is called Rex", False),
    ("User likes coffee", "User likes tea", False),
]


async def score(client: OllamaClient, template: str, label: str) -> int:
    print("=" * 70)
    print(label)
    print("=" * 70)
    correct = 0
    for a, b, want_same in PAIRS:
        raw = await client.chat(
            messages=[{"role": "user", "content": template.format(a=a, b=b)}],
            temperature=0.0,
            max_tokens=8,
            model=RP_MODEL,
        )
        answer = (raw or "").strip().lower()
        got = bool(re.match(r"^(duplicates|same|yes|true)\b", answer))
        ok = got == want_same
        correct += 1 if ok else 0
        mark = "PASS" if ok else "FAIL"
        print(
            f"  [{mark}] want={'dup' if want_same else 'diff':<4} got={answer[:12]!r:<14} "
            f"A: {a[:40]!r} B: {b[:40]!r}"
        )
    print(f"  --> {correct}/{len(PAIRS)}")
    return correct


async def main() -> int:
    client = OllamaClient()
    utility = os.environ.get("UTILITY_MODEL", "qwen2.5:7b-instruct-q4_K_M")
    print()
    a = await score(client, CURRENT, "CURRENT PROMPT (role-play model)")
    print()
    b = await score(client, STRICT, "STRICT CANDIDATE (role-play model)")
    print()
    c = await score(client, STRICT, "STRICT CANDIDATE (utility model)")
    print()
    print("=" * 70)
    print(
        f"current/rp {a}/{len(PAIRS)}   strict/rp {b}/{len(PAIRS)}   "
        f"strict/utility {c}/{len(PAIRS)}"
    )
    print("=" * 70)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
