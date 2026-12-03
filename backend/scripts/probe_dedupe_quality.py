"""Does the role-play model do the memory dedupe verdict well enough?

The dedupe verdict decides whether two notes about the user state the
SAME fact. It is destructive: a wrong "duplicates" merges two distinct
memories and the user silently loses one of them. The code's safety net
only covers exceptions, not wrong answers.

The verdict runs on the hot path -- every time a new memory is added --
so it cannot live on a separate model: the role-play model and a 7B
utility model evict each other, which costs 7-15 seconds per turn.

So the question is whether the 12B can be trusted with the verdict.

This runs the app's REAL prompt over the six pairs from the prompt
itself (the hard ones, with the measured cosine similarities) on BOTH
models, so the answer is a comparison rather than an opinion.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_dedupe_quality.py"
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.llm import OllamaClient  # noqa: E402
from app.services.memory_dedupe import _VERDICT_PROMPT  # noqa: E402

RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")
UTILITY_MODEL = os.environ.get("UTILITY_MODEL", "qwen2.5:7b-instruct-q4_K_M")

# The six worked examples from _VERDICT_PROMPT, with the verdict the
# prompt itself says is right. The first three are the hard ones.
PAIRS = [
    ("User likes pizza", "User enjoys pizza on fridays", True, "0.919 same topic"),
    (
        "User values romantic connection on dates",
        "User prefers an intimate, sensual date night",
        True,
        "0.887 same fact",
    ),
    (
        "User is quiet and avoids intense situations",
        "User prefers to stay out of harm",
        True,
        "0.854 same topic",
    ),
    ("User likes pictures of MJ", "User likes funny images", False, "0.804 different"),
    ("User's oven runs at 220", "User's oven runs at 230", False, "different"),
    ("User likes Michael Jackson", "User likes pictures of MJ", False, "different"),
]


async def verdict(client: OllamaClient, model: str, a: str, b: str) -> tuple[bool, str, float]:
    t0 = time.monotonic()
    raw = await client.chat(
        messages=[{"role": "user", "content": _VERDICT_PROMPT.format(a=a, b=b)}],
        temperature=0.0,
        max_tokens=8,
        model=model,
    )
    dt = time.monotonic() - t0
    answer = (raw or "").strip().lower()
    same = bool(re.match(r"^(duplicates|same|yes|true)\b", answer))
    return same, answer, dt


async def run_model(client: OllamaClient, model: str, label: str) -> int:
    print("=" * 70)
    print(f"{label}  (model={model})")
    print("=" * 70)
    correct = 0
    for a, b, want_same, note in PAIRS:
        got, raw, dt = await verdict(client, model, a, b)
        ok = got == want_same
        correct += 1 if ok else 0
        mark = "PASS" if ok else "FAIL"
        print(
            f"  [{mark}] want={'duplicates' if want_same else 'different':<10} "
            f"got={raw[:14]!r:<16} ({dt:5.1f}s)  {note}"
        )
        print(f"         A: {a[:52]}")
        print(f"         B: {b[:52]}")
    print(f"  --> {correct}/{len(PAIRS)} correct")
    return correct


async def main() -> int:
    client = OllamaClient()

    print()
    rp = await run_model(client, RP_MODEL, "ROLE-PLAY MODEL")
    print()
    util = await run_model(client, UTILITY_MODEL, "UTILITY MODEL (baseline)")

    print()
    print("=" * 70)
    print(f"SUMMARY   role-play {rp}/{len(PAIRS)}   utility {util}/{len(PAIRS)}")
    print("=" * 70)
    if rp < util:
        print("  The role-play model is LESS accurate than the utility model.")
        print("  A wrong verdict merges two distinct memories and loses one of them.")
    elif rp == util:
        print("  Equal accuracy -- the role-play model can take the verdict.")
    else:
        print("  The role-play model is more accurate.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
