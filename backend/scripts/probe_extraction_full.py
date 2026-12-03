"""Print the full raw extraction output from the role-play model.

The positive-last prompt variant makes the model produce content where
the shipped prompt produced "[]", but the JSON does not parse. This
prints enough of the raw output to see why.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_extraction_full.py"
"""
from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.llm import OllamaClient  # noqa: E402
from app.services.persona import PersonaService  # noqa: E402

RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")

CASES = [
    ("I love pineapple pizza and I'm allergic to shellfish",
     "Oh good to know, I'll remember that."),
    ("my daughter's name is Lily, she's 7", "That's adorable. Lily is a great name."),
    ("I moved to Seattle last March", "Seattle! Great city."),
]

OLD_TAIL = (
    'Output ONLY a JSON array. Example:\n'
    '[{"content": "User has a dog named Max", "category": "fact", '
    '"confidence": 0.95, "is_episodic": false, "event_date": null, '
    '"decay_rate": 0.0}]\n'
    'If nothing is worth remembering, output: []'
)
NEW_TAIL = (
    'Output ONLY a JSON array. If there is nothing worth remembering, '
    'output an empty array: []\n'
    "\n"
    "Otherwise output a JSON array in exactly this shape:\n"
    '[{"content": "User has a dog named Max", "category": "fact", '
    '"confidence": 0.95, "is_episodic": false, "event_date": null, '
    '"decay_rate": 0.0}]'
)


async def main() -> int:
    client = OllamaClient()
    svc = PersonaService(client)
    captured: list[str] = []
    real_chat = client.chat

    async def spy(messages, **kwargs):
        captured.append(messages[0]["content"])
        return await real_chat(messages, **kwargs)

    client.chat = spy  # type: ignore[method-assign]
    for user_text, twin_text in CASES:
        await svc.extract_memories_from_turn(
            db=None, user_id=None, user_text=user_text, twin_text=twin_text,
        )
    client.chat = real_chat  # type: ignore[method-assign]

    for (user_text, twin_text), prompt in zip(CASES, captured):
        print("=" * 70)
        print(f"INPUT: {user_text!r}")
        print("=" * 70)
        transformed = prompt.replace(OLD_TAIL, NEW_TAIL)
        for label, p in (("CURRENT", prompt), ("POSITIVE-LAST", transformed)):
            for temp in (0.0, 0.3):
                outs = []
                for _ in range(2):
                    raw = await real_chat(
                        messages=[{"role": "user", "content": p}],
                        temperature=temp, max_tokens=700, model=RP_MODEL,
                    )
                    outs.append(raw)
                counts = []
                for raw in outs:
                    n = raw.count('"content"')
                    counts.append(n)
                stable = "stable" if outs[0] == outs[1] else "VARIES"
                print(f"  {label:<15} temp={temp}  extracted={counts}  {stable}")
                for raw in outs:
                    print(f"      {raw[:150]!r}")
            print()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
