#!/usr/bin/env python3
"""App-level integration check: Ollama chat + ComfyUI image generation
through the backend's own service classes (not the raw HTTP APIs).

Run inside the backend container:
  cd /app/backend && PYTHONPATH=. python3 scripts/verify_integrations.py
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def test_ollama() -> None:
    from app.services.llm import OllamaClient

    llm = OllamaClient()
    t0 = time.time()
    try:
        reply = await llm.chat(
            [{"role": "user", "content": "Say exactly: PONG"}],
        )
        ok = "pong" in (reply or "").lower()
        print(f"[{'PASS' if ok else 'FAIL'}] ollama chat — {reply!r} in {time.time() - t0:.1f}s")
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] ollama chat — {type(exc).__name__}: {exc}")

    t0 = time.time()
    try:
        vec = await llm.embed("hello world")
        ok = isinstance(vec, list) and len(vec) == 1024
        print(f"[{'PASS' if ok else 'FAIL'}] ollama embed — dim={len(vec)} in {time.time() - t0:.1f}s")
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] ollama embed — {type(exc).__name__}: {exc}")


async def test_comfyui_app() -> None:
    from app.services.image_gen import ImageGenService

    svc = ImageGenService()
    print(f"    provider chain: {svc._parse_provider_chain()}")
    t0 = time.time()
    try:
        img = await svc.generate(
            prompt=(
                "photorealistic portrait of a red tulip in a glass vase on a "
                "wooden table, soft window light, shallow depth of field"
            ),
            aspect_ratio="1:1",
        )
        elapsed = time.time() - t0
        ok = img is not None and bool(img.image_bytes) and img.saved_path is not None
        size = img.saved_path.stat().st_size if (ok and img.saved_path) else 0
        print(
            f"[{'PASS' if ok else 'FAIL'}] comfyui image gen via app — "
            f"saved={img.saved_path} bytes={size} in {elapsed:.1f}s"
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] comfyui image gen via app — {type(exc).__name__}: {exc}")


async def main() -> None:
    print("=" * 72)
    print("Digital Twin — integration verification (Ollama + ComfyUI)")
    print("=" * 72)
    await test_ollama()
    await test_comfyui_app()


if __name__ == "__main__":
    asyncio.run(main())
