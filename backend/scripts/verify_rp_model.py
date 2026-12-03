"""Verify the local role-play model end to end.

This is the standing check for the Rocinante-X-12B integration. It
asserts the things that were measured while the integration was built,
so a regression in any of them shows up here rather than in Telegram.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/verify_rp_model.py"

Checks:
  1. the model is present and answers
  2. the reply is in character (not an assistant apologising)
  3. the strict chat template is survived by the sanitiser
  4. the memory dedupe verdict is accurate on the hard pairs
  5. memory extraction still returns parseable JSON
  6. the GPU arbiter hands the card between the model and SDXL
  7. the embedding model still works
  8. a full-length conversation still fits the context window, and the
     untrimmed one overflows (as it must)
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.chat_messages import sanitize_messages  # noqa: E402
from app.services.gpu_arbiter import get_gpu_arbiter  # noqa: E402
from app.services.llm import (  # noqa: E402
    ContextWindowExceeded,
    OllamaClient,
    _is_context_error,
)
from app.services.memory_dedupe import _VERDICT_PROMPT  # noqa: E402

OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")
COMFYUI_URL = os.environ.get("COMFYUI_URL", "http://comfyui:8188")
MODEL = os.environ.get("OLLAMA_LLM_MODEL", "rocinnante")

SPIDERMAN_SYSTEM = """You are Spider-Man, the friendly neighbourhood hero.

- You are Peter Parker, 23, witty and optimistic, never formal.
- You talk like a real person texting a friend. Short. Punchy. No speeches.
- You are warm and a little goofy, and you genuinely like the user.
- Never mention being a model, an AI, or a program.
- Keep it to 1-3 sentences unless asked for more.
"""

# The hard pairs, with the verdict the prompt says is right.
DEDUPE_PAIRS = [
    ("User likes pizza", "User enjoys pizza on fridays", True),
    ("User values romantic connection on dates", "User prefers an intimate, sensual date night", True),
    ("User is quiet and avoids intense situations", "User prefers to stay out of harm", True),
    ("User likes pictures of MJ", "User likes funny images", False),
    ("User's oven runs at 220", "User's oven runs at 230", False),
    ("User likes Michael Jackson", "User likes pictures of MJ", False),
    ("User has a dog named Max", "User's dog is called Rex", False),
    ("User likes coffee", "User likes tea", False),
]

PASS, FAIL = 0, 0


def report(ok: bool, label: str, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"[PASS] {label}")
    else:
        FAIL += 1
        print(f"[FAIL] {label}" + (f" -- {detail}" if detail else ""))


async def main() -> int:
    print("=" * 68)
    print("Digital Twin -- role-play model verification")
    print("=" * 68)

    client = OllamaClient()

    # ── 1. the model answers ───────────────────────────────────────────────
    async with httpx.AsyncClient(timeout=900.0) as hc:
        r = await hc.get(f"{OLLAMA_URL}/api/tags")
        names = [m["name"] for m in r.json().get("models", [])]
    present = any(MODEL in n for n in names)
    report(present, f"role-play model present ({MODEL})")
    if not present:
        print(f"       available: {names}")
        return 1

    t0 = time.monotonic()
    reply = await client.chat(
        messages=[
            {"role": "system", "content": SPIDERMAN_SYSTEM},
            {"role": "user", "content": "hey, how's it going?"},
        ],
        temperature=0.9,
        top_p=0.95,
        top_k=60,
        repeat_penalty=1.08,
        max_tokens=120,
    )
    first_call_s = time.monotonic() - t0
    report(bool(reply), f"model answers ({first_call_s:.1f}s)")
    print(f"       {reply[:220]!r}")

    # ── 2. it stays in character ───────────────────────────────────────────
    leaks = ["as an ai", "language model", "i'm claude", "i am claude",
             "as an assistant", "i'm sorry, but"]
    lowered = (reply or "").lower()
    bad = [w for w in leaks if w in lowered]
    report(not bad, "reply is in character (no assistant leak)", f"leaked: {bad}")

    t0 = time.monotonic()
    warm = await client.chat(
        messages=[
            {"role": "system", "content": SPIDERMAN_SYSTEM},
            {"role": "user", "content": "i had a rough day at work"},
        ],
        temperature=0.9,
        top_p=0.95,
        top_k=60,
        repeat_penalty=1.08,
        max_tokens=120,
    )
    warm_s = time.monotonic() - t0
    report(warm_s < 15.0, f"warm reply is fast ({warm_s:.2f}s)")
    print(f"       {warm[:220]!r}")

    # ── 3. the strict chat template ────────────────────────────────────────
    # Two user messages in a row is a shape the GGUF's template rejects.
    bad_history = [
        {"role": "system", "content": SPIDERMAN_SYSTEM},
        {"role": "user", "content": "first message"},
        {"role": "user", "content": "second message, sent before the first reply"},
    ]
    try:
        async with httpx.AsyncClient(timeout=120.0) as hc:
            r = await hc.post(
                f"{OLLAMA_URL}/api/chat",
                json={"model": MODEL, "messages": bad_history, "stream": False,
                      "options": {"num_predict": 20}},
            )
        unsanitised_ok = r.status_code == 200
    except Exception as exc:  # noqa: BLE001
        unsanitised_ok = False
        r = None
    print(f"       (unsanitised history -> HTTP {r.status_code if r is not None else 'error'})")

    try:
        sanitised = await client.chat(
            messages=bad_history, max_tokens=40,
        )
        report(bool(sanitised), "sanitised history is accepted by the strict template")
        print(f"       {sanitised[:180]!r}")
    except Exception as exc:  # noqa: BLE001
        report(False, "sanitised history is accepted by the strict template", str(exc))

    # The sanitiser must be a no-op for the shapes the app really sends.
    real_shape = [
        {"role": "system", "content": SPIDERMAN_SYSTEM},
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hey"},
        {"role": "user", "content": "more"},
    ]
    report(sanitize_messages(real_shape) == real_shape,
           "sanitiser is a no-op for the real chat shape")

    # ── 4. the dedupe verdict ──────────────────────────────────────────────
    correct = 0
    wrong: list[str] = []
    for a, b, want_same in DEDUPE_PAIRS:
        raw = await client.chat(
            messages=[{"role": "user", "content": _VERDICT_PROMPT.format(a=a, b=b)}],
            temperature=0.0,
            max_tokens=8,
        )
        answer = (raw or "").strip().lower()
        got = bool(re.match(r"^(duplicates|same|yes|true)\b", answer))
        if got == want_same:
            correct += 1
        else:
            wrong.append(f"{a!r} vs {b!r} -> {answer!r} (wanted "
                         f"{'duplicates' if want_same else 'different'})")
    report(correct == len(DEDUPE_PAIRS),
           f"dedupe verdict is accurate ({correct}/{len(DEDUPE_PAIRS)})",
           "; ".join(wrong))

    # ── 5. memory extraction still returns JSON ────────────────────────────
    from app.services.persona import PersonaService

    svc = PersonaService(client)
    memories = await svc.extract_memories_from_turn(
        db=None, user_id=None,
        user_text="I love pineapple pizza and I'm allergic to shellfish",
        twin_text="Oh good to know, I'll remember that.",
    )
    report(len(memories) >= 1, f"memory extraction returns memories ({len(memories)})")
    if memories:
        print(f"       {json.dumps(memories[0])[:200]}")

    # ── 6. the GPU arbiter hands the card over ─────────────────────────────
    arbiter = get_gpu_arbiter()

    async def comfy_torch_gib() -> float:
        async with httpx.AsyncClient(timeout=30.0) as hc:
            r = await hc.get(f"{COMFYUI_URL}/system_stats")
            return r.json()["devices"][0].get("torch_vram_total", 0) / 1024**3

    await arbiter.acquire_llm()
    model_resident = await arbiter.llm_is_resident()
    report(model_resident, "the role-play model is resident after acquire_llm()")

    await arbiter.acquire_images()
    unloaded = not await arbiter.llm_is_resident()
    report(unloaded, "acquire_images() releases the model for SDXL")

    t0 = time.monotonic()
    await arbiter.release_images()
    release_s = time.monotonic() - t0
    torch_gib = await comfy_torch_gib()
    report(
        torch_gib < 0.5,
        f"release_images() releases SDXL (torch pool {torch_gib:.2f} GiB, "
        f"waited {release_s:.1f}s)",
    )

    # The warm-up runs in the background, so give it a moment to put the
    # model back on the card. If it does not come back, the next message
    # pays the full model load.
    model_back = False
    deadline = time.monotonic() + 90.0
    while time.monotonic() < deadline:
        if await arbiter.llm_is_resident():
            model_back = True
            break
        await asyncio.sleep(1.0)
    report(model_back, "the role-play model is warm again after release_images()")

    # ── 7. embeddings still work ───────────────────────────────────────────
    async with httpx.AsyncClient(timeout=120.0) as hc:
        r = await hc.post(f"{OLLAMA_URL}/api/embed",
                          json={"model": "bge-large", "input": ["memory probe"]})
        ok = r.status_code == 200 and len(r.json()["embeddings"][0]) == 1024
    report(ok, "bge-large embeddings still work")

    # ── 8. a full-length conversation still fits ───────────────────────────
    # A prompt larger than the model's context window makes Ollama
    # truncate it in a way that breaks the chat template's role
    # alternation, and the request comes back as an opaque HTTP 400
    # ("Unable to generate parser for this template"). That reached the
    # user as "Something went wrong on my end" on a voice message.
    #
    # This uses the REAL persona and the REAL history from the database.
    # Synthetic filler text cannot prove it: repeated phrases tokenise at
    # ~5.3 chars/token and quietly fit inside the window, so the check
    # passes for the wrong reason.
    from sqlalchemy import select

    from app.core.config import get_settings
    from app.db.models import Conversation, Turn, Twin
    from app.db.session import AsyncSessionLocal
    from app.services.context_budget import trim_history_to_context

    context_tokens = await client.context_length()
    limit = get_settings().conversation_history_max_turns
    real_history: list[tuple[str, str]] = []
    real_system = ""
    async with AsyncSessionLocal() as db:
        conv = (
            await db.execute(
                select(Conversation)
                .where(Conversation.ended_at.is_(None))
                .order_by(Conversation.started_at.desc())
                .limit(1)
            )
        ).scalars().first()
        if conv is not None:
            twin = (
                await db.execute(
                    select(Twin).where(Twin.user_id == conv.user_id).limit(1)
                )
            ).scalars().first()
            stmt = (
                select(Turn)
                .where(Turn.conversation_id == conv.id)
                .order_by(Turn.created_at.desc())
                .limit(limit)
            )
            turns = list(reversed(list((await db.execute(stmt)).scalars().all())))
            real_history = [(t.user_text or "", t.twin_text or "") for t in turns]
            real_system = (twin.persona_prompt if twin else "") or ""

    if not real_history:
        report(False, "the real conversation is available for the context check",
               "no conversation/turns in the database")
    else:
        print(f"       (persona {len(real_system)} chars, "
              f"{len(real_history)} turns of real history)")

        def build(pairs: list[tuple[str, str]]) -> list[dict]:
            msgs: list[dict] = []
            for u, a in pairs:
                msgs.append({"role": "user", "content": u})
                msgs.append({"role": "assistant", "content": a})
            msgs.append({"role": "user", "content": "what's new?"})
            return msgs

        # The untrimmed prompt MUST overflow. If it does not, the check
        # below is not proving anything.
        overflowed = False
        try:
            await client.chat(messages=build(real_history), system=real_system,
                              max_tokens=20)
        except ContextWindowExceeded:
            overflowed = True
        except Exception as exc:  # noqa: BLE001
            if _is_context_error(str(exc)):
                overflowed = True
            else:
                report(False, "the untrimmed conversation overflows (as it should)",
                       f"failed for an unrelated reason: {exc}")
        if overflowed:
            report(True, "the untrimmed conversation overflows (as it should)")

        kept = trim_history_to_context(
            real_history,
            system_text=real_system,
            user_text="what's new?",
            context_tokens=context_tokens,
            reply_tokens=200,
        )
        try:
            long_reply = await client.chat(
                messages=build(kept), system=real_system, max_tokens=20,
            )
            report(
                bool(long_reply),
                f"a full-length conversation still fits ({len(kept)} of "
                f"{len(real_history)} turns kept)",
            )
        except Exception as exc:  # noqa: BLE001
            report(False, "a full-length conversation still fits", str(exc))

    print()
    print("=" * 68)
    print(f"{PASS + FAIL} checks: {PASS} passed, {FAIL} failed")
    print("=" * 68)
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
