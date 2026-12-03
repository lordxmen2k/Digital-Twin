"""Dump the raw memory-extraction output from the role-play model.

The parsed result was 0 memories for every input, and the responses
came back in 0.2-0.8 s, which is far too short for a 587-token prompt
and up to 700 generated tokens. This prints what the model actually
says, unparsed.
"""
from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.llm import OllamaClient  # noqa: E402
from app.services.persona import PersonaService  # noqa: E402

RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")


async def main() -> int:
    client = OllamaClient()
    client.utility_model = RP_MODEL
    svc = PersonaService(client)

    # Capture the exact prompt the service sends by wrapping chat().
    captured: dict[str, object] = {}
    real_chat = client.chat

    async def spy(messages, **kwargs):
        captured["messages"] = messages
        captured["kwargs"] = kwargs
        return await real_chat(messages, **kwargs)

    client.chat = spy  # type: ignore[method-assign]

    user_text = "I love pineapple pizza and I'm allergic to shellfish"
    twin_text = "Oh good to know, I'll remember that."
    await svc.extract_memories_from_turn(
        db=None, user_id=None, user_text=user_text, twin_text=twin_text,
    )

    messages = captured["messages"]
    prompt = messages[0]["content"]
    kwargs = captured["kwargs"]

    print("=" * 70)
    print("KWARGS")
    print("=" * 70)
    print(kwargs)
    print()
    print("=" * 70)
    print("PROMPT (first 900 chars)")
    print("=" * 70)
    print(prompt[:900])
    print("...")
    print()

    raw = await real_chat(
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3,
        max_tokens=700,
        model=RP_MODEL,
    )
    print("=" * 70)
    print(f"RAW OUTPUT ({len(raw)} chars)")
    print("=" * 70)
    print(repr(raw[:2000]))
    print()

    print("=" * 70)
    print("THE SAME PROMPT WITH A SYSTEM PROMPT")
    print("=" * 70)
    raw2 = await real_chat(
        messages=[
            {
                "role": "system",
                "content": (
                    "You are a precise data-extraction service. You read a "
                    "conversation turn and return only a JSON array of the "
                    "user's facts. You never add prose, explanations or "
                    "apologies."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.3,
        max_tokens=700,
        model=RP_MODEL,
    )
    print(repr(raw2[:2000]))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
