"""Can the role-play model do the utility work?

The coexistence probe proved that a separate 7B utility model cannot
share the card with the role-play model: every call evicts the other,
and an alternating turn costs 7-15 seconds of pure model-load overhead.

So either the utility work moves onto the role-play model, or it needs a
model small enough to coexist (there is no room -- bge-large already
takes 0.58 GiB of the ~1.1 GiB left over).

This runs the app's REAL utility code paths with the role-play model
forced in, and checks that the output still parses:

  1. memory extraction   -> JSON array of memories
  2. memory dedupe       -> a one-word verdict
  3. persona generation  -> a JSON persona object
  4. image prompt rewrite-> one line of prose

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_utility_quality.py"
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.llm import OllamaClient  # noqa: E402
from app.services.persona import PersonaService  # noqa: E402

RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")


def strip_fences(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip().rstrip("`").strip()
    return raw


async def main() -> int:
    client = OllamaClient()
    # Force the role-play model onto every call.
    client.utility_model = RP_MODEL
    svc = PersonaService(client)

    failures = 0

    print("=" * 70)
    print("1. MEMORY EXTRACTION (the real PersonaService code path)")
    print("=" * 70)
    cases = [
        (
            "I love pineapple pizza and I'm allergic to shellfish",
            "Oh good to know, I'll remember that.",
        ),
        (
            "my daughter's name is Lily, she's 7",
            "That's adorable. Lily is a great name.",
        ),
        (
            "I moved to Seattle last March",
            "Seattle! Great city.",
        ),
        (
            "hey what's up",
            "Not much! You?",
        ),
    ]
    for user_text, twin_text in cases:
        t0 = time.monotonic()
        memories = await svc.extract_memories_from_turn(
            db=None,  # not used by the method
            user_id=None,  # not used by the method
            user_text=user_text,
            twin_text=twin_text,
        )
        dt = time.monotonic() - t0
        n = len(memories)
        parsed = "n/a"
        if n:
            first = memories[0]
            parsed = f"{first.get('category')} / episodic={first.get('is_episodic')}"
        print(f"  [{dt:5.1f}s] {user_text[:44]!r} -> {n} memories ({parsed})")
        if n:
            print(f"           {json.dumps(memories[0])[:170]}")

    print()
    print("=" * 70)
    print("2. MEMORY DEDUGE VERDICT")
    print("=" * 70)
    from app.services.memory_dedupe import _VERDICT_PROMPT

    for a, b, expect in [
        ("User likes tea", "User enjoys drinking tea", "duplicate"),
        ("User likes tea", "User hates coffee", "different"),
    ]:
        raw = await client.chat(
            messages=[
                {"role": "user", "content": _VERDICT_PROMPT.format(a=a, b=b)}
            ],
            temperature=0.0,
            max_tokens=8,
            model=RP_MODEL,
        )
        verdict = raw.strip().lower()[:40]
        ok = expect.split()[0] in verdict
        print(f"  {'PASS' if ok else 'FAIL'}: {a!r} vs {b!r} -> {verdict!r} (want {expect})")
        if not ok:
            failures += 1

    print()
    print("=" * 70)
    print("3. PERSONA GENERATION (strict JSON object)")
    print("=" * 70)
    from app.services.persona import PERSONA_GENERATION_SYSTEM_PROMPT

    raw = await client.chat(
        messages=[
            {
                "role": "user",
                "content": (
                    "Build a persona profile for this user based on their questionnaire responses.\n\n"
                    "# Questionnaire answers:\n"
                    "They are a 29-year-old graphic designer. They like horror movies and cold brew.\n"
                    "They work late and get anxious about deadlines. They grew up in Ohio.\n\n"
                    "Output ONLY the JSON object, nothing else."
                ),
            }
        ],
        system=PERSONA_GENERATION_SYSTEM_PROMPT,
        temperature=0.5,
        max_tokens=2500,
        model=RP_MODEL,
    )
    cleaned = strip_fences(raw)
    try:
        obj = json.loads(cleaned)
        keys = sorted(obj.keys())[:8]
        print(f"  PASS: parsed JSON object with keys {keys}")
    except json.JSONDecodeError as exc:
        print(f"  FAIL: not valid JSON ({exc})")
        print(f"  raw: {raw[:400]!r}")
        failures += 1

    print()
    print("=" * 70)
    print("4. IMAGE PROMPT REWRITE (prose, no JSON)")
    print("=" * 70)
    raw = await client.generate(
        prompt=(
            "You are an expert image prompt engineer. Rewrite the user's request into a "
            "single detailed image generation prompt for an AI image model. Output ONLY "
            "the prompt text, no preamble, no quotes. Keep it under 100 words.\n\n"
            "User request: a picture of me as Spider-Man"
        ),
        temperature=0.7,
        max_tokens=250,
        model=RP_MODEL,
    )
    text = (raw or "").strip()
    print(f"  {text[:300]!r}")
    if len(text) < 20:
        print("  FAIL: empty rewrite")
        failures += 1

    print()
    print("=" * 70)
    print(f"RESULT: {failures} failure(s)")
    print("=" * 70)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
