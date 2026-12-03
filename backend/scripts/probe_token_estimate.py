"""Calibrate the character-to-token ratio for this model's chat template.

The chat path has to know how big a prompt is BEFORE it sends it, so it
needs a local estimate. Ollama 0.40.19 has no /api/tokenize endpoint,
so the estimate is calibrated against real prompt_eval_count values.

Measured so far:
    persona prompt, 6651 chars -> 1673 tokens  (3.98 chars/token)

This measures the conversation history the same way, and the per-message
template overhead ("[INST]", "[/INST]", the eos token), which is what
turns a short exchange into a longer prompt.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_token_estimate.py"
"""
from __future__ import annotations

import asyncio
import os
import sys

import httpx
from sqlalchemy import select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.models import Conversation, Turn, Twin  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402

OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")
MODEL = os.environ.get("OLLAMA_LLM_MODEL", "rocinnante")
CURRENT = "Hey, Spidey, how's it going today?"


async def count(client: httpx.AsyncClient, messages: list[dict]) -> int:
    r = await client.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            "model": MODEL,
            "messages": messages,
            "stream": False,
            "options": {"num_predict": 1, "temperature": 0.0},
        },
    )
    r.raise_for_status()
    return r.json().get("prompt_eval_count", 0)


async def main() -> int:
    async with AsyncSessionLocal() as db:
        conv = (
            await db.execute(
                select(Conversation)
                .where(Conversation.ended_at.is_(None))
                .order_by(Conversation.started_at.desc())
                .limit(1)
            )
        ).scalars().first()
        twin = (
            await db.execute(select(Twin).where(Twin.user_id == conv.user_id).limit(1))
        ).scalars().first()
        turns = list(
            reversed(
                list(
                    (
                        await db.execute(
                            select(Turn)
                            .where(Turn.conversation_id == conv.id)
                            .order_by(Turn.created_at.desc())
                            .limit(50)
                        )
                    ).scalars().all()
                )
            )
        )
        persona = (twin.persona_prompt if twin else "") or ""

    history_chars = sum(
        len(t.user_text or "") + len(t.twin_text or "") for t in turns
    )
    history_chars += len(CURRENT)

    msgs: list[dict] = []
    for t in turns:
        msgs.append({"role": "user", "content": t.user_text})
        msgs.append({"role": "assistant", "content": t.twin_text})
    msgs.append({"role": "user", "content": CURRENT})

    async with httpx.AsyncClient(timeout=300.0) as client:
        no_system = await count(client, msgs)

        # The persona + the FULL 50 turns overflows the context window, so
        # the system-prompt delta is measured against 30 turns, which fit.
        msgs30 = msgs[: 30 * 2 + 1]
        no_system30 = await count(client, msgs30)
        with_system30 = await count(
            client, [{"role": "system", "content": persona}] + msgs30
        )

        one_turn = [
            {"role": "user", "content": turns[0].user_text},
            {"role": "assistant", "content": turns[0].twin_text},
        ]
        one_turn_tokens = await count(client, one_turn)
        one_turn_chars = len(turns[0].user_text or "") + len(turns[0].twin_text or "")

    n_messages = len(msgs)
    system_tokens = with_system30 - no_system30
    print(f"messages                 : {n_messages}")
    print(f"history + current chars  : {history_chars}")
    print(f"tokens without system    : {no_system}")
    print(f"tokens with system (30)  : {with_system30}")
    print(f"system prompt tokens     : {system_tokens}")
    print(f"persona chars            : {len(persona)}")
    print(f"chars/token (persona)    : {len(persona) / max(1, system_tokens):.3f}")
    print(f"chars/token (history)    : {history_chars / max(1, no_system):.3f}")
    print()
    print(f"one turn: {one_turn_chars} chars -> {one_turn_tokens} tokens")
    print(
        "  -> implied per-message template overhead: "
        f"{(one_turn_tokens - one_turn_chars / 3.98) / 2:.1f} tokens/message"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
