"""Reproduce the real failing turn and prove the trim fixes it.

The user's bug was a voice message that answered "Something went wrong on my
end". The cause was a prompt larger than the model's context window
(num_ctx 8192): Ollama truncated it in a way that broke the chat template's
role alternation, and the request came back as an opaque HTTP 400.

The synthetic check in verify_rp_model.py could not prove this, because
repetitive filler text tokenises at ~5.3 chars/token and simply did not
overflow. This probe uses the REAL data instead:

  * the live persona prompt for the user's twin
  * the REAL conversation history from the database
  * the REAL user turn that failed

and shows, side by side:

  A) the untrimmed prompt  -> must fail (this is the user's bug)
  B) the trimmed prompt    -> must succeed

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_context_trim.py"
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
from app.services.context_budget import (  # noqa: E402
    estimate_full_prompt_tokens,
    trim_history_to_context,
)

OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")
MODEL = os.environ.get("OLLAMA_LLM_MODEL", "rocinnante")

# The turn that failed, verbatim from the log.
FAILED_USER_TURN = "Hey, Spidey, how's it going today?"


async def send(
    client: httpx.AsyncClient, messages: list[dict], system: str | None, label: str
) -> tuple[bool, dict, str]:
    payload: dict = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 8},
    }
    if system:
        payload["messages"] = [{"role": "system", "content": system}] + messages
    r = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
    ok = r.status_code == 200
    detail = "" if ok else r.text[:200].replace("\n", " ")
    data = r.json() if ok else {}
    print(f"   {label:44} -> HTTP {r.status_code}")
    if ok:
        print(
            f"      prompt_tokens={data.get('prompt_eval_count')} "
            f"eval_tokens={data.get('eval_count')}"
        )
    else:
        print(f"      {detail}")
    return ok, data, detail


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

    history = [(t.user_text or "", t.twin_text or "") for t in turns]
    hist_chars = sum(len(u) + len(a) for u, a in history)
    print(
        f"persona = {len(persona)} chars | history = {len(history)} turns "
        f"/ {hist_chars} chars | window = 8192 tokens"
    )
    print()

    def build(pairs: list[tuple[str, str]]) -> list[dict]:
        msgs: list[dict] = []
        for u, a in pairs:
            msgs.append({"role": "user", "content": u})
            msgs.append({"role": "assistant", "content": a})
        msgs.append({"role": "user", "content": FAILED_USER_TURN})
        return msgs

    async with httpx.AsyncClient(timeout=600.0) as client:
        print("A) the UNTRIMMED prompt -- this is what the user hit:")
        ok_a, _, _ = await send(client, build(history), persona, "persona + all history")
        if ok_a:
            print("      !! did not overflow -- the check below proves nothing")
            return 1

        print()
        print("B) the TRIMMED prompt -- what the fix sends:")
        kept = trim_history_to_context(
            history,
            system_text=persona,
            user_text=FAILED_USER_TURN,
            context_tokens=8192,
            reply_tokens=200,
        )
        est = estimate_full_prompt_tokens(
            persona, FAILED_USER_TURN, kept
        )
        print(
            f"      kept {len(kept)}/{len(history)} turns, "
            f"estimated prompt = {est} tokens (limit 8192)"
        )
        ok_b, data_b, _ = await send(client, build(kept), persona, "persona + trimmed history")

    print()
    print("=" * 68)
    print(f"untrimmed overflows: {not ok_a} | trimmed succeeds: {ok_b}")
    if ok_b:
        print(f"reply: {data_b.get('message', {}).get('content', '')[:160]!r}")
    print("=" * 68)
    return 0 if (not ok_a and ok_b) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
