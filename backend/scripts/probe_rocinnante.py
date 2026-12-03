"""Probe the local role-play model (Rocinante-X-12B) on THIS machine.

Everything in the design of the role-play model was decided by numbers
from this script, not from a table of estimates: how much VRAM the
model actually occupies, how fast it actually generates, whether it
actually stays on the GPU, and whether the GGUF's strict chat template
actually breaks on the shapes the app can produce.

Run it inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_rocinnante.py"

It talks to Ollama over HTTP and reads the GPU state through ComfyUI's
/system_stats, which reports the whole card's free VRAM.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.chat_messages import sanitize_messages  # noqa: E402

OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")
COMFYUI_URL = os.environ.get("COMFYUI_URL", "http://comfyui:8188")
MODEL = os.environ.get("RP_MODEL", "rocinnante")

SPIDERMAN_SYSTEM = """You are Spider-Man, the friendly neighbourhood hero.

- You are Peter Parker, 23, witty and optimistic, never formal.
- You talk like a real person texting a friend. Short. Punchy. No speeches.
- You are warm and a little goofy, and you genuinely like the user.
- Never mention being a model, an AI, or a program.
- Keep it to 1-3 sentences unless asked for more.
"""


def _hr(title: str) -> None:
    print()
    print("=" * 68)
    print(title)
    print("=" * 68)


def vram() -> tuple[float, float, float]:
    """(total GiB, free GiB, torch pool GiB) for the whole GPU."""
    try:
        r = httpx.get(f"{COMFYUI_URL}/system_stats", timeout=20.0)
        r.raise_for_status()
        dev = r.json()["devices"][0]
        return (
            dev["vram_total"] / 1024**3,
            dev["vram_free"] / 1024**3,
            dev["torch_vram_total"] / 1024**3,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"  (vram read failed: {exc})")
        return (0.0, 0.0, 0.0)


async def chat(
    messages: list[dict[str, str]],
    *,
    options: dict | None = None,
    keep_alive: str | None = None,
) -> dict:
    """Raw POST to Ollama's /api/chat. No sanitising -- we want to see
    exactly what the server does with the messages we give it."""
    payload: dict = {"model": MODEL, "messages": messages, "stream": False}
    if options:
        payload["options"] = options
    if keep_alive is not None:
        payload["keep_alive"] = keep_alive
    async with httpx.AsyncClient(timeout=600.0) as client:
        r = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:600]}")
        return r.json()


async def ollama_ps() -> str:
    """Ollama's /api/ps -- the running models and their VRAM split.

    size_vram is the part of the model that lives on the GPU; if it is
    less than the model size, the rest is on system RAM (CPU offload).
    """
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(f"{OLLAMA_URL}/api/ps")
            r.raise_for_status()
            models = r.json().get("models", [])
        if not models:
            return "(no model loaded)"
        lines = []
        for m in models:
            size = m.get("size", 0) / 1024**3
            vram = m.get("size_vram", 0) / 1024**3
            offload = 100.0 * (1 - vram / size) if size else 0.0
            lines.append(
                f"{m.get('name')}: {size:.2f} GiB total, {vram:.2f} GiB on GPU "
                f"({offload:.0f}% offloaded to CPU)"
            )
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        return f"(ollama ps failed: {exc})"


async def main() -> int:
    _hr("1. MODEL IS PRESENT AND READY")
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(f"{OLLAMA_URL}/api/tags")
        names = [m["name"] for m in r.json().get("models", [])]
    print(f"  ollama models: {len(names)}")
    # Ollama stores it as "rocinnante:latest"; match on prefix like the
    # app's health check does.
    present = any(MODEL in n for n in names)
    print(f"  '{MODEL}' present: {present}")
    if not present:
        print("  FAIL: role-play model not created")
        return 1

    total, free_before, pool = vram()
    print(f"  VRAM before      : {free_before:.2f} GiB free of {total:.2f} GiB "
          f"(torch pool {pool:.2f} GiB)")

    _hr("2. FIRST GENERATION (includes the model load)")
    t0 = time.monotonic()
    try:
        data = await chat(
            [
                {"role": "system", "content": SPIDERMAN_SYSTEM},
                {"role": "user", "content": "hey, how's it going?"},
            ],
            options={"temperature": 0.9, "top_p": 0.95, "top_k": 60,
                     "repeat_penalty": 1.08, "num_predict": 120},
        )
    except Exception as exc:  # noqa: BLE001
        print(f"  FAIL: {exc}")
        return 1
    wall = time.monotonic() - t0

    load_s = data.get("load_duration", 0) / 1e9
    total_s = data.get("total_duration", 0) / 1e9
    prompt_n = data.get("prompt_eval_count", 0)
    gen_n = data.get("eval_count", 0)
    gen_tps = data.get("eval_count", 0) / (data.get("eval_duration", 0) / 1e9) if data.get("eval_duration") else 0.0
    prompt_tps = prompt_n / (data.get("prompt_eval_duration", 0) / 1e9) if data.get("prompt_eval_duration") else 0.0

    print(f"  wall clock       : {wall:.2f} s")
    print(f"  model load       : {load_s:.2f} s")
    print(f"  total (llama)    : {total_s:.2f} s")
    print(f"  prompt eval      : {prompt_n} tok @ {prompt_tps:.1f} tok/s")
    print(f"  generation       : {gen_n} tok @ {gen_tps:.1f} tok/s")
    print(f"  reply            : {data['message']['content'][:300]!r}")

    _hr("3. WHERE THE WEIGHTS LIVE")
    print("  " + (await ollama_ps()).replace("\n", "\n  "))
    total, free_after, pool = vram()
    used = free_before - free_after
    print(f"  VRAM after       : {free_after:.2f} GiB free")
    print(f"  model VRAM cost  : {used:.2f} GiB")
    print(f"  headroom left    : {free_after:.2f} GiB")
    if free_after < 0.5:
        print("  WARNING: less than 0.5 GiB headroom -- the arbiter must free "
              "SDXL before this model loads.")

    _hr("4. THE STRICT TEMPLATE: UNSANITISED (EXPECTED TO FAIL)")
    bad = [
        {"role": "system", "content": SPIDERMAN_SYSTEM},
        {"role": "user", "content": "first message"},
        {"role": "user", "content": "second message, sent before the first reply"},
    ]
    try:
        data = await chat(bad, options={"num_predict": 20})
        print(f"  UNEXPECTED: server accepted it -> {data['message']['content'][:200]!r}")
        print("  (the template did not raise -- the sanitiser is still worth keeping)")
    except Exception as exc:  # noqa: BLE001
        print(f"  FAILED as predicted: {str(exc)[:400]}")

    _hr("5. THE STRICT TEMPLATE: SANITISED (EXPECTED TO WORK)")
    try:
        data = await chat(sanitize_messages(bad), options={"num_predict": 60})
        print(f"  OK: {data['message']['content'][:300]!r}")
    except Exception as exc:  # noqa: BLE401
        print(f"  FAIL: {exc}")
        return 1

    _hr("6. UNLOAD AND RELOAD (the photo-request handoff cost)")
    t0 = time.monotonic()
    await chat(
        [{"role": "user", "content": "hi"}],
        options={"num_predict": 1},
        keep_alive=0,
    )
    unload_s = time.monotonic() - t0
    print(f"  unload (keep_alive=0): {unload_s:.2f} s")

    t0 = time.monotonic()
    data = await chat(
        [{"role": "user", "content": "hi"}],
        options={"num_predict": 20},
    )
    reload_s = time.monotonic() - t0
    print(f"  reload + generate   : {reload_s:.2f} s")
    print(f"  reply                : {data['message']['content'][:200]!r}")

    _hr("7. PERSONA FIDELITY")
    probes = [
        ("greeting", "hey!"),
        ("identity", "who are you?"),
        ("emotion", "i had a rough day at work"),
        ("short", "why?"),
    ]
    for label, prompt in probes:
        data = await chat(
            [
                {"role": "system", "content": SPIDERMAN_SYSTEM},
                {"role": "user", "content": prompt},
            ],
            options={"temperature": 0.9, "top_p": 0.95, "top_k": 60,
                     "repeat_penalty": 1.08, "num_predict": 120},
        )
        reply = data["message"]["content"].strip()
        print(f"  [{label}] -> {reply[:220]!r}")
        bad_words = ["as an ai", "language model", "i'm sorry, but"]
        if any(b in reply.lower() for b in bad_words):
            print(f"    !! {label}: assistant-style leak detected")

    _hr("8. UTILITY MODEL STILL WORKS (embeddings)")
    async with httpx.AsyncClient(timeout=120.0) as client:
        r = await client.post(
            f"{OLLAMA_URL}/api/embed",
            json={"model": "bge-large", "input": ["memory probe"]},
        )
        if r.status_code == 200:
            vec = r.json()["embeddings"][0]
            print(f"  bge-large embedding: {len(vec)} dims (expected 1024)")
        else:
            print(f"  bge-large embedding FAILED: HTTP {r.status_code} {r.text[:200]}")

    total, free_end, pool = vram()
    print()
    print(f"  FINAL VRAM: {free_end:.2f} GiB free of {total:.2f} GiB")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
