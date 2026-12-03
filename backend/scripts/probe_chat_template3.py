"""Bisect the 400: is it the context window?

Reproduced so far (scripts/probe_chat_template2.py):

    history only, no system message        -> HTTP 200
    35-char system message + history       -> HTTP 200
    6651-char persona prompt + history     -> HTTP 400
    961-char search context + history      -> HTTP 400

The message ROLES are identical in every case, so the difference has to
be something about the prompt as a whole. The suspicion is the context
window: the model runs with num_ctx 8192 (backend/models/rocinnante.Modelfile),
the 50-turn history already eats most of it, and adding a system message
pushes the total over. Ollama truncates an over-long prompt -- and if it
drops an odd number of messages from the front, the list starts on an
ASSISTANT turn and the template's alternation check fails.

This tests the length hypothesis directly: the same system message with
shorter histories, and the same history with a larger num_ctx.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_chat_template3.py"
"""
from __future__ import annotations

import asyncio
import os
import sys

import httpx
from sqlalchemy import select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import get_settings  # noqa: E402
from app.db.models import Conversation, Twin, Turn  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402

OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")
MODEL = os.environ.get("OLLAMA_LLM_MODEL", "rocinnante")


async def send(
    client: httpx.AsyncClient, messages: list[dict], label: str, num_ctx: int | None = None
) -> tuple[bool, dict]:
    options: dict = {"temperature": 0.0, "num_predict": 4}
    if num_ctx:
        options["num_ctx"] = num_ctx
    payload = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "options": options,
    }
    r = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
    ok = r.status_code == 200
    detail = "" if ok else r.text[:150].replace("\n", " ")
    print(f"   {label:46} -> HTTP {r.status_code} {detail}")
    if ok:
        data = r.json()
        print(
            f"      prompt_tokens={data.get('prompt_eval_count')} "
            f"eval_tokens={data.get('eval_count')}"
        )
    return ok, data if ok else {}


async def main() -> int:
    limit = get_settings().conversation_history_max_turns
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
        stmt = (
            select(Turn)
            .where(Turn.conversation_id == conv.id)
            .order_by(Turn.created_at.desc())
            .limit(limit)
        )
        turns = list(reversed(list((await db.execute(stmt)).scalars().all())))
        persona = (twin.persona_prompt if twin else "") or ""
    print(f"persona = {len(persona)} chars, history = {len(turns)} turns")

    def build(n_turns: int, system: str | None) -> list[dict]:
        msgs: list[dict] = []
        for turn in turns[:n_turns]:
            msgs.append({"role": "user", "content": turn.user_text})
            msgs.append({"role": "assistant", "content": turn.twin_text})
        msgs.append({"role": "user", "content": "Hey, Spidey, how's it going today?"})
        if system:
            msgs = [{"role": "system", "content": system}] + msgs
        return msgs

    async with httpx.AsyncClient(timeout=300.0) as client:
        print()
        print("A) persona + N turns of history:")
        for n in (5, 10, 20, 30, 40, 50):
            await send(client, build(n, persona), f"persona + {n} turns")

        print()
        print("B) N turns of history, no system message:")
        for n in (30, 50):
            await send(client, build(n, None), f"no system + {n} turns")

        print()
        print("C) system message of growing size, 50 turns of history:")
        for size in (100, 500, 1000, 2000, 4000):
            await send(client, build(50, "x" * size), f"'x' * {size} + 50 turns")

        print()
        print("D) persona + 50 turns, but a bigger context window:")
        await send(client, build(50, persona), "persona + 50 turns, num_ctx=16384", num_ctx=16384)
        await send(client, build(50, persona), "persona + 50 turns, num_ctx=32768", num_ctx=32768)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
