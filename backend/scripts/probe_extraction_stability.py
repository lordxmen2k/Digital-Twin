"""Is the role-play model deterministic on the extraction prompt?

The same prompt, the same parameters, gave "[]" in one run and a real
JSON array in another. That has to be settled before any prompt tuning
means anything: if the output is unstable, a prompt that "works" is
just a prompt that worked once.

Runs the identical request N times and prints the first part of each
answer.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_extraction_stability.py"
"""
from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.llm import OllamaClient  # noqa: E402
from app.services.persona import PersonaService  # noqa: E402

RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")
N = 6


async def main() -> int:
    client = OllamaClient()
    svc = PersonaService(client)
    captured: list[str] = []
    real_chat = client.chat

    async def spy(messages, **kwargs):
        captured.append(messages[0]["content"])
        return await real_chat(messages, **kwargs)

    client.chat = spy  # type: ignore[method-assign]
    await svc.extract_memories_from_turn(
        db=None, user_id=None,
        user_text="I love pineapple pizza and I'm allergic to shellfish",
        twin_text="Oh good to know, I'll remember that.",
    )
    client.chat = real_chat  # type: ignore[method-assign]
    prompt = captured[0]

    print("=" * 70)
    print(f"SAME PROMPT, {N} CALLS, temperature 0.3")
    print("=" * 70)
    for i in range(N):
        raw = await real_chat(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3, max_tokens=700, model=RP_MODEL,
        )
        print(f"  {i + 1}: {len(raw):>5} chars  {raw[:110]!r}")

    print()
    print("=" * 70)
    print(f"SAME PROMPT, {N} CALLS, temperature 0.0")
    print("=" * 70)
    for i in range(N):
        raw = await real_chat(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0, max_tokens=700, model=RP_MODEL,
        )
        print(f"  {i + 1}: {len(raw):>5} chars  {raw[:110]!r}")

    print()
    print("=" * 70)
    print("A SIMPLE FACT QUESTION (is the model itself stable?)")
    print("=" * 70)
    for i in range(3):
        raw = await real_chat(
            messages=[{"role": "user", "content": "Name three fruits. Just the names."}],
            temperature=0.3, max_tokens=60, model=RP_MODEL,
        )
        print(f"  {i + 1}: {raw[:110]!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
