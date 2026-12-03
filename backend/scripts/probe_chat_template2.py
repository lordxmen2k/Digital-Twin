"""Reproduce the 400 with the EXACT inputs of the failed turn.

The failed turn is known:

    audio transcript  "Hey, Spidey, how's it going today?"
    searxng_search    n_results=3   -> the search context was non-empty
    has_memories=False  has_image=False  n_history=50

A replay of the same message list (50 turns from the database) with a
stand-in system prompt returned HTTP 200. The two things the replay did
not have are the REAL system prompt -- the twin's persona -- and the
REAL search context, which is appended to it.

This rebuilds both, sends the result, and then peels them apart one at a
time to find which one the template objects to.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_chat_template2.py"
"""
from __future__ import annotations

import asyncio
import os
import sys

import httpx
from sqlalchemy import select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import get_settings  # noqa: E402
from app.db.models import Conversation, Twin, Turn, User  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.services.search import SearchService  # noqa: E402

OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")
MODEL = os.environ.get("OLLAMA_LLM_MODEL", "rocinnante")

# The transcript of the audio that failed.
USER_TEXT = "Hey, Spidey, how's it going today?"


async def send(client: httpx.AsyncClient, messages: list[dict], label: str) -> bool:
    payload = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 4},
    }
    r = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
    ok = r.status_code == 200
    detail = "" if ok else r.text[:220]
    print(f"   {label:52} -> HTTP {r.status_code} {detail}")
    return ok


async def main() -> int:
    settings = get_settings()
    limit = settings.conversation_history_max_turns

    async with AsyncSessionLocal() as db:
        conv = (
            await db.execute(
                select(Conversation)
                .where(Conversation.ended_at.is_(None))
                .order_by(Conversation.started_at.desc())
                .limit(1)
            )
        ).scalars().first()
        user = (
            await db.execute(select(User).where(User.id == conv.user_id).limit(1))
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

    search = SearchService()
    search_context = ""
    try:
        search_context = await search.search_summary(USER_TEXT, max_results=3)
    except Exception as exc:  # noqa: BLE001
        print(f"(search failed: {exc})")

    print(f"persona prompt  : {len(persona)} chars")
    print(f"search context  : {len(search_context)} chars")
    print(f"search excerpt  : {search_context[:300]!r}")
    print()

    messages: list[dict] = []
    for turn in turns:
        messages.append({"role": "user", "content": turn.user_text})
        messages.append({"role": "assistant", "content": turn.twin_text})
    messages.append({"role": "user", "content": USER_TEXT})

    async with httpx.AsyncClient(timeout=300.0) as client:
        print("A) no system message at all:")
        await send(client, messages, "history only")

        print()
        print("B) persona prompt as the system message:")
        await send(
            client,
            [{"role": "system", "content": persona}] + messages,
            "persona only",
        )

        print()
        print("C) search context as the system message:")
        await send(
            client,
            [{"role": "system", "content": search_context}] + messages,
            "search only",
        )

        print()
        print("D) persona + search context (what twin.py actually sends):")
        full_system = persona
        if search_context:
            full_system += f"\n\n{search_context}"
        await send(
            client,
            [{"role": "system", "content": full_system}] + messages,
            "persona + search",
        )

        print()
        print("E) persona + search context, but the search context alone:")
        await send(
            client,
            [{"role": "system", "content": search_context.strip()}] + messages,
            "search stripped",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
