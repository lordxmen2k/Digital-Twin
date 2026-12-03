"""Can the role-play model extract memories?

Measured problem: with the shipped extraction prompt the role-play
model returns a literal "[]" for every input, including ones with two
obvious facts in them. The 7B model extracts them fine.

Hypothesis: the prompt ENDS with the line

    If nothing is worth remembering, output: []

and a role-play model pattern-matches the last instruction it is given.
The fix would be the same shape as the dedupe fix -- move the negative
example away from the end and leave a positive one there.

This scores prompt variants over four inputs, with the 7B model's
answers as the reference, and checks the JSON actually parses.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_extraction_prompt.py"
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
    ("I love pineapple pizza and I'm allergic to shellfish",
     "Oh good to know, I'll remember that.", 2),
    ("my daughter's name is Lily, she's 7", "That's adorable. Lily is a great name.", 2),
    ("I moved to Seattle last March", "Seattle! Great city.", 1),
    ("hey what's up", "Not much! You?", 0),
]

EXTRACT_SYSTEM = (
    "You are a precise data-extraction service. You read a conversation "
    "turn and return only a JSON array of the user's facts. You never add "
    "prose, explanations or apologies."
)


def strip_fences(raw: str) -> str:
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip().rstrip("`").strip()
    return raw


def variant_current(prompt: str) -> str:
    return prompt


def variant_positive_last(prompt: str) -> str:
    """Move the empty-array fallback off the end; end with a filled one."""
    old = (
        'Output ONLY a JSON array. Example:\n'
        '[{"content": "User has a dog named Max", "category": "fact", '
        '"confidence": 0.95, "is_episodic": false, "event_date": null, '
        '"decay_rate": 0.0}]\n'
        'If nothing is worth remembering, output: []'
    )
    new = (
        'Output ONLY a JSON array. If there is nothing worth remembering, '
        'output an empty array: []\n'
        "\n"
        "Otherwise output a JSON array in exactly this shape:\n"
        '[{"content": "User has a dog named Max", "category": "fact", '
        '"confidence": 0.95, "is_episodic": false, "event_date": null, '
        '"decay_rate": 0.0}]'
    )
    if old not in prompt:
        return prompt
    return prompt.replace(old, new)


async def run(client: OllamaClient, model: str, prompt: str, system: str | None):
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    raw = await client.chat(
        messages=messages, temperature=0.3, max_tokens=700, model=model,
    )
    cleaned = strip_fences(raw)
    try:
        parsed = json.loads(cleaned)
        if not isinstance(parsed, list):
            parsed = []
    except json.JSONDecodeError:
        parsed = None  # unparseable
    return raw, parsed


async def score(client: OllamaClient, model: str, label: str, transform, system=None):
    print("=" * 70)
    print(f"{label}  (model={model})")
    print("=" * 70)
    svc = PersonaService(client)
    captured: list[str] = []
    real_chat = client.chat

    async def spy(messages, **kwargs):
        captured.append(messages[0]["content"])
        return await real_chat(messages, **kwargs)

    client.chat = spy  # type: ignore[method-assign]
    try:
        for user_text, twin_text, want in CASES:
            await svc.extract_memories_from_turn(
                db=None, user_id=None, user_text=user_text, twin_text=twin_text,
            )
    finally:
        client.chat = real_chat  # type: ignore[method-assign]

    exact = 0
    for (user_text, twin_text, want), raw_prompt in zip(CASES, captured):
        prompt = transform(raw_prompt)
        raw, parsed = await run(client, model, prompt, system)
        if parsed is None:
            print(f"  [UNPARSEABLE] want {want}, got raw {raw[:80]!r}")
            continue
        n = len(parsed)
        ok = n == want
        exact += 1 if ok else 0
        first = parsed[0].get("content", "")[:52] if parsed else ""
        print(f"  [{'PASS' if ok else 'FAIL'}] want {want} got {n}  {first!r}")
    print(f"  --> {exact}/{len(CASES)} exact counts")
    return exact


async def main() -> int:
    client = OllamaClient()
    print()
    a = await score(client, UTILITY_MODEL, "REFERENCE", variant_current)
    print()
    b = await score(client, RP_MODEL, "CURRENT PROMPT", variant_current)
    print()
    c = await score(client, RP_MODEL, "POSITIVE-LAST VARIANT", variant_positive_last)
    print()
    d = await score(client, RP_MODEL, "POSITIVE-LAST + SYSTEM", variant_positive_last,
                    system=EXTRACT_SYSTEM)
    print()
    print("=" * 70)
    print(f"reference {a}/{len(CASES)}   current {b}/{len(CASES)}   "
          f"positive-last {c}/{len(CASES)}   +system {d}/{len(CASES)}")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
