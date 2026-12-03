"""How long does ComfyUI actually take to release SDXL?

Measured defect: `GpuArbiter.release_images()` reported SDXL still resident
because the arbiter's 30 s wait expired, yet ComfyUI's torch pool had
dropped to 0.03 GiB shortly afterwards. The arbiter's timeout is either
too short, or it is waiting on the wrong signal, or POST /free does not
do what we assume it does.

This measures the real sequence end to end:

  1. queue an SDXL job and wait for it to finish (this is what loads SDXL)
  2. record ComfyUI's torch_vram_total with SDXL resident
  3. POST /free with unload_models + free_memory
  4. poll /system_stats and record how long until torch_vram_total drops

It then repeats the release a second time, from an already-released
state, so the "already free" path is measured too.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_comfyui_release.py"
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
import uuid

import httpx

COMFYUI_URL = os.environ.get("COMFYUI_URL", "http://comfyui:8188")
CHECKPOINT = os.environ.get("COMFYUI_CHECKPOINT", "juggernautXL_v9.safetensors")
GIB = 1024**3


def workflow(steps: int = 12, size: int = 512) -> dict:
    return {
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": int.from_bytes(os.urandom(4), "big"),
                "steps": steps,
                "cfg": 7,
                "sampler_name": "euler",
                "scheduler": "normal",
                "denoise": 1.0,
                "model": ["4", 0],
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["5", 0],
            },
        },
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": CHECKPOINT}},
        "5": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": size, "height": size, "batch_size": 1},
        },
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "a red cube", "clip": ["4", 1]}},
        "7": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": "blurry, low quality", "clip": ["4", 1]},
        },
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "probe", "images": ["8", 0]}},
    }


async def torch_gib(client: httpx.AsyncClient) -> float:
    try:
        r = await client.get(f"{COMFYUI_URL}/system_stats")
        r.raise_for_status()
        return r.json()["devices"][0].get("torch_vram_total", 0) / GIB
    except Exception as exc:  # noqa: BLE001
        print(f"    (system_stats failed: {exc})")
        return 0.0


async def wait_job(client: httpx.AsyncClient, timeout: float = 180.0) -> float:
    client_id = f"probe-{uuid.uuid4().hex[:8]}"
    t0 = time.monotonic()
    r = await client.post(
        f"{COMFYUI_URL}/prompt", json={"prompt": workflow(), "client_id": client_id}
    )
    r.raise_for_status()
    prompt_id = r.json()["prompt_id"]
    while time.monotonic() - t0 < timeout:
        await asyncio.sleep(0.5)
        hr = await client.get(f"{COMFYUI_URL}/history/{prompt_id}")
        if hr.status_code == 200 and prompt_id in hr.json():
            return time.monotonic() - t0
    raise TimeoutError(f"job {prompt_id} did not finish in {timeout}s")


async def measure_release(client: httpx.AsyncClient, label: str) -> float | None:
    before = await torch_gib(client)
    t0 = time.monotonic()
    r = await client.post(
        f"{COMFYUI_URL}/free", json={"unload_models": True, "free_memory": True}
    )
    post_ms = (time.monotonic() - t0) * 1000
    r.raise_for_status()
    print(f"  [{label}] torch_vram before={before:.2f} GiB   POST /free returned in {post_ms:.0f} ms")
    while time.monotonic() - t0 < 180:
        await asyncio.sleep(0.25)
        now = await torch_gib(client)
        if now < 0.5:
            elapsed = time.monotonic() - t0
            print(f"  [{label}] RELEASED after {elapsed:.1f} s   torch_vram now={now:.3f} GiB")
            return elapsed
    now = await torch_gib(client)
    print(f"  [{label}] STILL RESIDENT after 180 s   torch_vram={now:.2f} GiB")
    return None


async def main() -> int:
    async with httpx.AsyncClient(timeout=240.0) as client:
        print("=" * 70)
        print("STEP 1 -- load SDXL with a real job")
        print("=" * 70)
        secs = await wait_job(client)
        print(f"  job finished in {secs:.1f} s")
        loaded = await torch_gib(client)
        print(f"  torch_vram_total with SDXL resident: {loaded:.2f} GiB")

        print()
        print("=" * 70)
        print("STEP 2 -- release with SDXL resident")
        print("=" * 70)
        t1 = await measure_release(client, "resident")

        print()
        print("=" * 70)
        print("STEP 3 -- release again, already released")
        print("=" * 70)
        t2 = await measure_release(client, "already-free")

        print()
        print("=" * 70)
        print("STEP 4 -- reload, then release with free_memory only (no unload_models)")
        print("=" * 70)
        secs = await wait_job(client)
        print(f"  job finished in {secs:.1f} s")
        loaded = await torch_gib(client)
        print(f"  torch_vram_total with SDXL resident: {loaded:.2f} GiB")
        t0 = time.monotonic()
        r = await client.post(f"{COMFYUI_URL}/free", json={"free_memory": True})
        r.raise_for_status()
        while time.monotonic() - t0 < 60:
            await asyncio.sleep(0.25)
            now = await torch_gib(client)
            if now < 0.5:
                print(f"  [free_memory-only] RELEASED after {time.monotonic() - t0:.1f} s")
                break
        else:
            print(f"  [free_memory-only] still {await torch_gib(client):.2f} GiB after 60 s")

        # STEP 4's job was WARM (the checkpoint was already cached), while
        # STEP 2's was cold. So the 67 s in STEP 2 could be the cold job
        # still settling rather than unload_models being slow. These two
        # steps use a warm job, so they isolate the parameter.
        print()
        print("=" * 70)
        print("STEP 5 -- WARM job, then unload_models + free_memory")
        print("=" * 70)
        secs = await wait_job(client)
        print(f"  job finished in {secs:.1f} s")
        print(f"  torch_vram_total with SDXL resident: {await torch_gib(client):.2f} GiB")
        t5 = await measure_release(client, "warm+unload_models")

        print()
        print("=" * 70)
        print("STEP 6 -- WARM job, then unload_models ONLY (no free_memory)")
        print("=" * 70)
        secs = await wait_job(client)
        print(f"  job finished in {secs:.1f} s")
        print(f"  torch_vram_total with SDXL resident: {await torch_gib(client):.2f} GiB")
        t0 = time.monotonic()
        r = await client.post(f"{COMFYUI_URL}/free", json={"unload_models": True})
        r.raise_for_status()
        t6 = None
        while time.monotonic() - t0 < 120:
            await asyncio.sleep(0.25)
            now = await torch_gib(client)
            if now < 0.5:
                t6 = time.monotonic() - t0
                print(f"  [unload_models-only] RELEASED after {t6:.1f} s")
                break
        else:
            print(f"  [unload_models-only] still {await torch_gib(client):.2f} GiB after 120 s")

    print()
    print("=" * 70)
    print(f"SUMMARY: cold resident->free {t1}   already-free {t2}"
          f"   warm unload_models+free_memory {t5}   warm unload_models only {t6}")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
