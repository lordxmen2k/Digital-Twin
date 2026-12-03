"""Benchmark the local role-play model: throughput, latency, VRAM.

The first probe run produced a number that did not match the hardware:
11.9 tok/s generation on a 4070 Super with 41/41 layers on the GPU is
roughly 5x slower than the card should manage. This script isolates
the variables -- warm model vs cold, prompt-eval rate vs generation
rate, and time-to-first-token -- so the cause can be identified rather
than guessed at.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/bench_rocinnante.py"
"""
from __future__ import annotations

import asyncio
import os
import statistics
import sys
import time

import httpx

OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")
MODEL = os.environ.get("RP_MODEL", "rocinnante")

SYSTEM = """You are Spider-Man, the friendly neighbourhood hero.

- You are Peter Parker, 23, witty and optimistic, never formal.
- You talk like a real person texting a friend. Short. Punchy. No speeches.
- You are warm and a little goofy, and you genuinely like the user.
- Never mention being a model, an AI, or a program.
- Keep it to 1-3 sentences unless asked for more.
"""

HISTORY = [
    {"role": "user", "content": "hey, what's up?"},
    {"role": "assistant", "content": "Hey! Just swung by. What's going on?"},
    {"role": "user", "content": "nothing much, work was rough today"},
    {"role": "assistant", "content": "Oh man, rough days suck. What happened?"},
]


async def one_shot(client: httpx.AsyncClient, n_predict: int) -> dict:
    messages = [
        {"role": "system", "content": SYSTEM},
        *HISTORY,
        {"role": "user", "content": "tell me a fun story about the last time you saved a bus"},
    ]
    payload = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "options": {
            "temperature": 0.9,
            "top_p": 0.95,
            "top_k": 60,
            "repeat_penalty": 1.08,
            "num_predict": n_predict,
        },
    }
    t0 = time.monotonic()
    r = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
    wall = time.monotonic() - t0
    r.raise_for_status()
    d = r.json()
    gen_ns = d.get("eval_duration", 0)
    pre_ns = d.get("prompt_eval_duration", 0)
    return {
        "wall": wall,
        "load": d.get("load_duration", 0) / 1e9,
        "total": d.get("total_duration", 0) / 1e9,
        "prompt_n": d.get("prompt_eval_count", 0),
        "gen_n": d.get("eval_count", 0),
        "gen_tps": (d.get("eval_count", 0) / (gen_ns / 1e9)) if gen_ns else 0.0,
        "pre_tps": (
            d.get("prompt_eval_count", 0) / (pre_ns / 1e9)
            if pre_ns
            else 0.0
        ),
        "gen_s": gen_ns / 1e9,
        "pre_s": pre_ns / 1e9,
        "text": d["message"]["content"],
    }


async def main() -> int:
    async with httpx.AsyncClient(timeout=900.0) as client:
        print("=" * 70)
        print("COLD START (model not loaded)")
        print("=" * 70)
        r = await one_shot(client, 120)
        print(f"  wall {r['wall']:.2f}s | load {r['load']:.2f}s | "
              f"prompt {r['prompt_n']} tok @ {r['pre_tps']:.1f} tok/s ({r['pre_s']:.2f}s) | "
              f"gen {r['gen_n']} tok @ {r['gen_tps']:.1f} tok/s ({r['gen_s']:.2f}s)")

        print()
        print("=" * 70)
        print("WARM RUNS (model resident)")
        print("=" * 70)
        runs = []
        for i in range(3):
            r = await one_shot(client, 200)
            runs.append(r)
            print(f"  run {i + 1}: wall {r['wall']:.2f}s | load {r['load']:.2f}s | "
                  f"prompt {r['prompt_n']} tok @ {r['pre_tps']:.1f} tok/s | "
                  f"gen {r['gen_n']} tok @ {r['gen_tps']:.1f} tok/s")

        gen_tps = [x["gen_tps"] for x in runs if x["gen_tps"]]
        pre_tps = [x["pre_tps"] for x in runs if x["pre_tps"]]
        walls = [x["wall"] for x in runs]
        if gen_tps:
            print()
            print(f"  generation  : median {statistics.median(gen_tps):.1f} tok/s "
                  f"(min {min(gen_tps):.1f}, max {max(gen_tps):.1f})")
        if pre_tps:
            print(f"  prompt eval : median {statistics.median(pre_tps):.1f} tok/s")
        print(f"  wall/turn   : median {statistics.median(walls):.2f}s")

        print()
        print("  sample reply:")
        print("   ", runs[-1]["text"][:500].replace("\n", "\n    "))

        print()
        print("=" * 70)
        print("SHORT REPLY (what a voice message actually costs)")
        print("=" * 70)
        shorts = []
        for i in range(3):
            r = await one_shot(client, 60)
            shorts.append(r)
            print(f"  run {i + 1}: wall {r['wall']:.2f}s | gen {r['gen_n']} tok "
                  f"@ {r['gen_tps']:.1f} tok/s")
        print(f"  median wall : {statistics.median([x['wall'] for x in shorts]):.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
