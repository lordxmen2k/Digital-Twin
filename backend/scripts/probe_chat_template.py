"""Reproduce the strict-template 400 on the real conversation history.

The bot answered a voice message with "Something went wrong on my end".
The backend log says:

    llm_chat_http_error  status=400
      "After the optional system message, conversation roles must
       alternate user/assistant/user/assistant/..."

That is the GGUF's chat template refusing the message list. The
sanitiser in app/services/chat_messages.py is supposed to make that
impossible, so either it is not in the running container or the shape
it produces is still wrong.

This builds the message list the way services/twin.py does -- from the
REAL conversation in the database, with the REAL history limit -- sends
it to the running model, and then narrows down which turn breaks it.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_chat_template.py"
"""
from __future__ import annotations

import asyncio
import os
import sys

import httpx
from sqlalchemy import select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import get_settings  # noqa: E402
from app.db.models import Conversation, Turn  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402

OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")
MODEL = os.environ.get("OLLAMA_LLM_MODEL", "rocinnante")
SYSTEM = "You are Spider-Man, the friendly neighbourhood hero."


async def send(client: httpx.AsyncClient, messages: list[dict]) -> tuple[int, str]:
    payload = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 4},
    }
    r = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
    if r.status_code != 200:
        return r.status_code, r.text[:400]
    return r.status_code, r.json().get("message", {}).get("content", "")[:120]


async def main() -> int:
    settings = get_settings()
    limit = settings.conversation_history_max_turns
    print(f"history limit = {limit}")

    async with AsyncSessionLocal() as db:
        conv = (
            await db.execute(
                select(Conversation)
                .where(Conversation.ended_at.is_(None))
                .order_by(Conversation.started_at.desc())
                .limit(1)
            )
        ).scalars().first()
        if conv is None:
            print("no active conversation")
            return 1
        stmt = (
            select(Turn)
            .where(Turn.conversation_id == conv.id)
            .order_by(Turn.created_at.desc())
            .limit(limit)
        )
        turns = list((await db.execute(stmt)).scalars().all())
    history = list(reversed(turns))

    messages: list[dict] = []
    for turn in history:
        messages.append({"role": "user", "content": turn.user_text})
        messages.append({"role": "assistant", "content": turn.twin_text})
    messages.append({"role": "user", "content": "what's new?"})

    print(f"turns in history = {len(history)}, messages = {len(messages)}")
    roles = [m["role"] for m in messages]
    print(f"roles: {roles[:8]} ... {roles[-6:]}")
    # Where does the alternation break, if it does?
    broken = [i for i, r in enumerate(roles) if (r == "user") != (i % 2 == 0)]
    print(f"roles breaking the alternation rule: {broken[:20]}")

    async with httpx.AsyncClient(timeout=300.0) as client:
        print()
        print("A) exactly what twin.py sends (no system message):")
        status, body = await send(client, messages)
        print(f"   -> HTTP {status}: {body}")

        print()
        print("B) the same, with a leading system message:")
        with_system = [{"role": "system", "content": SYSTEM}] + messages
        status, body = await send(client, with_system)
        print(f"   -> HTTP {status}: {body}")

        print()
        print("C) the same, after sanitize_messages():")
        from app.services.chat_messages import sanitize_messages

        sanitised = sanitize_messages(with_system)
        sroles = [m["role"] for m in sanitised]
        broken = [i for i, r in enumerate(sroles) if (r == "user") != (i % 2 == 0)]
        print(f"   sanitised roles: {sroles[:8]} ... {sroles[-6:]}")
        print(f"   breaking the alternation rule: {broken[:20]}")
        status, body = await send(client, sanitised)
        print(f"   -> HTTP {status}: {body}")

        print()
        print("D) narrowing down: how many turns does it take to break?")
        for n in (1, 2, 3, 5, 10, 20, 30, 40, 50):
            if n > len(history):
                break
            subset = []
            for turn in history[:n]:
                subset.append({"role": "user", "content": turn.user_text})
                subset.append({"role": "assistant", "content": turn.twin_text})
            subset.append({"role": "user", "content": "what's new?"})
            status, body = await send(client, subset)
            print(f"   turns={n:3d} messages={len(subset):3d} -> HTTP {status}")
            if status != 200:
                print(f"      {body[:300]}")
                break
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
