"""Can the role-play model and the utility model share the card?

The role-play model occupies ~9.6 GiB and the 7B utility model needs
~4.7 GiB. On a card with ~10.7 GiB usable, that does not add up -- so
if the utility model is loaded while the role-play model is resident,
Ollama has to evict something.

The question that decides the design is WHICH something, and what it
costs per turn. This script measures it:

  1. load the role-play model, note its VRAM
  2. run a utility call while it is resident
  3. check whether the role-play model survived
  4. run a role-play call and time it

If the role-play model gets evicted every turn, every message pays a
model reload, and the utility model has to be small enough (or absent)
to coexist.
"""
from __future__ import annotations

import asyncio
import os
import time

import httpx

OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")
RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")
UTILITY_MODEL = os.environ.get("UTILITY_MODEL", "qwen2.5:7b-instruct-q4_K_M")


async def ps(client: httpx.AsyncClient) -> list[dict]:
    r = await client.get(f"{OLLAMA_URL}/api/ps")
    r.raise_for_status()
    return r.json().get("models", [])


async def describe(client: httpx.AsyncClient, label: str) -> None:
    models = await ps(client)
    if not models:
        print(f"  [{label}] (nothing loaded)")
        return
    for m in models:
        size = m.get("size", 0) / 1024**3
        vram = m.get("size_vram", 0) / 1024**3
        print(
            f"  [{label}] {m.get('name'):<32} {size:.2f} GiB total, "
            f"{vram:.2f} GiB on GPU"
        )


async def chat(
    client: httpx.AsyncClient, model: str, text: str, num_predict: int = 40
) -> dict:
    t0 = time.monotonic()
    r = await client.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            "model": model,
            "messages": [{"role": "user", "content": text}],
            "stream": False,
            "options": {"num_predict": num_predict, "temperature": 0.3},
        },
    )
    wall = time.monotonic() - t0
    r.raise_for_status()
    d = r.json()
    gen_ns = d.get("eval_duration", 0)
    return {
        "wall": wall,
        "load": d.get("load_duration", 0) / 1e9,
        "gen_tps": (d.get("eval_count", 0) / (gen_ns / 1e9)) if gen_ns else 0.0,
        "gen_n": d.get("eval_count", 0),
        "text": d["message"]["content"],
    }


async def main() -> int:
    async with httpx.AsyncClient(timeout=900.0) as client:
        print("=" * 70)
        print("1. LOAD THE ROLE-PLAY MODEL")
        print("=" * 70)
        r = await chat(client, RP_MODEL, "hi", 20)
        print(f"  first call: wall {r['wall']:.2f}s (load {r['load']:.2f}s) "
              f"gen {r['gen_tps']:.1f} tok/s")
        await describe(client, "after RP load")

        print()
        print("=" * 70)
        print("2. UTILITY CALL WHILE THE ROLE-PLAY MODEL IS RESIDENT")
        print("=" * 70)
        r = await chat(
            client,
            UTILITY_MODEL,
            'Extract facts as JSON. User said: "I love pizza". Output: [{"content":"likes pizza"}]',
            40,
        )
        print(f"  utility call: wall {r['wall']:.2f}s (load {r['load']:.2f}s) "
              f"gen {r['gen_tps']:.1f} tok/s")
        print(f"  output: {r['text'][:120]!r}")
        await describe(client, "after utility")

        print()
        print("=" * 70)
        print("3. DOES THE ROLE-PLAY MODEL SURVIVE? (the per-turn cost)")
        print("=" * 70)
        r = await chat(client, RP_MODEL, "say hi", 20)
        print(f"  RP call: wall {r['wall']:.2f}s (load {r['load']:.2f}s) "
              f"gen {r['gen_tps']:.1f} tok/s")
        await describe(client, "after RP again")

        print()
        print("=" * 70)
        print("4. ALTERNATING (what a real turn looks like)")
        print("=" * 70)
        for i in range(2):
            t0 = time.monotonic()
            await chat(client, RP_MODEL, "hey", 20)
            t1 = time.monotonic()
            await chat(
                client,
                UTILITY_MODEL,
                'Extract JSON. User said: "hello". Output: []',
                20,
            )
            t2 = time.monotonic()
            print(f"  turn {i + 1}: RP {t1 - t0:.2f}s | utility {t2 - t1:.2f}s "
                  f"| total {t2 - t0:.2f}s")
            await describe(client, f"turn {i + 1} end")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
