"""Serialise access to the single GPU between the role-play LLM and SDXL.

Measured on this machine (RTX 4070 Super, 12 GB, `scripts/probe_rocinnante.py`):

  role-play model resident   ~9.6 GiB   (weights 7876 MiB + KV + CUDA ctx)
  SDXL resident in ComfyUI    6.34 GiB
  desktop / WDDM / browsers   ~1.3 GiB
  card total                 11.99 GiB

9.6 + 6.34 does not fit. The two have to be swapped.

The good news is that the chat path never needs them at the same time: the
reply is generated first (`services/twin.py`), and only then is an image
requested. This module owns that swap.

  acquire_llm()     ComfyUI releases SDXL, so the model can load.
  acquire_images()  Ollama releases the model, so SDXL can load.
  release_images()  ComfyUI releases SDXL again, so the model can come back.

A single lock serialises the whole thing, so a background memory
extraction cannot race an image generation and have both models try to
load at once.

Why the explicit waiting
------------------------
The two "free" calls are asynchronous with respect to the caller:
ComfyUI returns from POST /free before PyTorch has actually released
the memory, and Ollama returns from the unload request before the
runner has dropped the weights. If the next load starts too early it
either fails with an out-of-memory error or silently offloads part of
the model to system RAM -- which is much slower and looks like a
hardware problem rather than a race.

So we wait on the observable state:
  - ComfyUI's own `torch_vram_total` (its PyTorch allocator's footprint),
    which is accurate and drops from 6.34 GiB to ~0.03 GiB when SDXL is
    released.
  - Ollama's `/api/ps`, which lists the models currently resident.

Note that ComfyUI's `vram_free` is NOT a reliable signal here: on
Windows/WDDM it under-reports another container's allocation, so it
showed 9.3 GiB "free" at a moment when nvidia-smi showed 1.2 GiB free.
The host's nvidia-smi is the ground truth, and it is not reachable
from inside the container.
"""
from __future__ import annotations

import asyncio
import contextlib
import os
from dataclasses import dataclass
from typing import AsyncIterator

import httpx
import structlog

logger = structlog.get_logger(__name__)

# ComfyUI's torch pool is considered "released" below this. It is 6.34
# GiB with SDXL loaded and 0.03 GiB without it, so the threshold is not
# close to either.
_COMFY_TORCH_FREE_GIB = 0.5


@dataclass(frozen=True)
class GpuArbiterConfig:
    """Where the arbiter talks to and what it is allowed to do."""

    comfyui_url: str
    ollama_url: str
    llm_model: str
    # "handoff"  -- unload the LLM so SDXL can have the card (fast chat,
    #               the model reloads afterwards).
    # "keep"     -- leave the LLM loaded and let SDXL share the card
    #               (no reload, but the model offloads to system RAM and
    #               every reply gets slower).
    strategy: str = "handoff"
    # How long to wait for ComfyUI to actually let go of SDXL.
    #
    # Measured (scripts/probe_comfyui_release.py): the release takes
    # 2.6-3.5 s when the SDXL weights are already in the page cache, and
    # up to 67 s when they have just been faulted in from disk -- which
    # is what the first photo request after a container start does. A
    # 30 s budget expired in the middle of that cold release, and the
    # arbiter then believed SDXL was still holding the card.
    timeout_s: float = 120.0


class GpuArbiter:
    """Owns the swap between the role-play model and SDXL."""

    def __init__(
        self,
        config: GpuArbiterConfig,
        client: httpx.AsyncClient | None = None,
    ):
        self.config = config
        self._lock = asyncio.Lock()
        self._client = client

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.config.timeout_s)
        return self._client

    async def aclose(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    # ── ComfyUI ────────────────────────────────────────────────────────────
    async def free_comfyui(self) -> bool:
        """Ask ComfyUI to unload SDXL and release its VRAM.

        Returns True if the release completed (or was already complete).
        Takes the lock; the internal _free_comfyui does not.
        """
        async with self._lock:
            return await self._free_comfyui()

    async def _free_comfyui(self) -> bool:
        """Ask ComfyUI to unload SDXL and release its VRAM.

        Returns True if the release completed (or was already complete).
        """
        client = await self._ensure_client()
        try:
            r = await client.post(
                f"{self.config.comfyui_url}/free",
                json={"unload_models": True, "free_memory": True},
            )
            r.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            # Not fatal: if ComfyUI is down there is nothing to free.
            logger.warning("gpu_comfyui_free_failed", error=str(exc))
            return False

        deadline = asyncio.get_event_loop().time() + self.config.timeout_s
        while asyncio.get_event_loop().time() < deadline:
            try:
                r = await client.get(f"{self.config.comfyui_url}/system_stats")
                r.raise_for_status()
                dev = r.json()["devices"][0]
                torch_gib = dev.get("torch_vram_total", 0) / 1024**3
            except Exception:  # noqa: BLE001
                torch_gib = 0.0
            if torch_gib < _COMFY_TORCH_FREE_GIB:
                logger.info("gpu_comfyui_released", torch_vram_gib=round(torch_gib, 2))
                return True
            await asyncio.sleep(0.25)
        logger.warning("gpu_comfyui_release_timeout")
        return False

    # ── Ollama ─────────────────────────────────────────────────────────────
    async def unload_llm(self) -> bool:
        """Ask Ollama to drop the role-play model.

        Ollama's documented unload is an empty generate with keep_alive 0.
        Takes the lock; the internal _unload_llm does not.
        """
        async with self._lock:
            return await self._unload_llm()

    async def _unload_llm(self) -> bool:
        """Ask Ollama to drop the role-play model.

        Ollama's documented unload is an empty generate with keep_alive 0.
        """
        client = await self._ensure_client()
        try:
            r = await client.post(
                f"{self.config.ollama_url}/api/generate",
                json={"model": self.config.llm_model, "keep_alive": 0},
            )
            r.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            logger.warning("gpu_llm_unload_failed", error=str(exc))
            return False

        deadline = asyncio.get_event_loop().time() + self.config.timeout_s
        while asyncio.get_event_loop().time() < deadline:
            if not await self.llm_is_resident():
                logger.info("gpu_llm_unloaded", model=self.config.llm_model)
                return True
            await asyncio.sleep(0.25)
        logger.warning("gpu_llm_unload_timeout", model=self.config.llm_model)
        return False

    async def llm_is_resident(self) -> bool:
        client = await self._ensure_client()
        try:
            r = await client.get(f"{self.config.ollama_url}/api/ps")
            r.raise_for_status()
            models = r.json().get("models", [])
        except Exception:  # noqa: BLE001
            return False
        return any(self.config.llm_model in m.get("name", "") for m in models)

    # ── The slots ──────────────────────────────────────────────────────────
    # The lock is held for the WHOLE slot, not just the acquire and the
    # release. Holding it only for those two would let a chat turn and an
    # image generation run at the same time, both trying to put a model
    # on a card that cannot hold two.
    async def acquire_llm(self) -> None:
        """Make room for the role-play model.

        Called before the chat path runs. If the model is already
        resident there is no VRAM pressure, so SDXL is left alone --
        unloading and reloading it for nothing would cost seconds on
        every turn. Only when the model is NOT resident do we release
        SDXL, because the model needs 9.6 GiB and SDXL holds 6.34 GiB.
        """
        async with self._lock:
            if await self.llm_is_resident():
                return
            await self._free_comfyui()

    async def acquire_images(self) -> None:
        """Make room for SDXL.

        Under "handoff" this unloads the role-play model first, because
        SDXL (6.34 GiB) cannot fit alongside it (9.6 GiB). Under "keep"
        the model stays and SDXL has to share what is left.
        """
        async with self._lock:
            if self.config.strategy == "handoff":
                await self._unload_llm()

    async def release_images(self) -> None:
        """Give the card back to the role-play model.

        Also kicks off a background warm-up, because the next thing that
        happens after an image is usually another message, and the model
        takes ~10 s to reload. Starting the reload now overlaps it with
        the user's typing time.
        """
        async with self._lock:
            await self._free_comfyui()
        asyncio.create_task(self._warm_up())

    @contextlib.asynccontextmanager
    async def llm_slot(self) -> AsyncIterator[None]:
        """Hold the GPU for the chat path."""
        async with self._lock:
            if not await self.llm_is_resident():
                await self._free_comfyui()
            try:
                yield
            finally:
                pass  # The model stays resident; that is the point.

    @contextlib.asynccontextmanager
    async def image_slot(self) -> AsyncIterator[None]:
        """Hold the GPU for image generation."""
        async with self._lock:
            if self.config.strategy == "handoff":
                await self._unload_llm()
            try:
                yield
            finally:
                await self._free_comfyui()
        # The warm-up runs outside the lock: it is a background task and
        # must not block the next slot.
        asyncio.create_task(self._warm_up())

    async def _warm_up(self) -> None:
        """Load the model ahead of the next request. Best effort."""
        client = await self._ensure_client()
        try:
            await client.post(
                f"{self.config.ollama_url}/api/generate",
                json={
                    "model": self.config.llm_model,
                    "prompt": " ",
                    "stream": False,
                    "options": {"num_predict": 1},
                    "keep_alive": "30m",
                },
            )
            logger.info("gpu_llm_warmup_done", model=self.config.llm_model)
        except Exception as exc:  # noqa: BLE001
            logger.warning("gpu_llm_warmup_failed", error=str(exc))


_arbiter: GpuArbiter | None = None


def get_gpu_arbiter() -> GpuArbiter:
    """The process-wide arbiter."""
    global _arbiter
    if _arbiter is None:
        _arbiter = GpuArbiter(
            GpuArbiterConfig(
                comfyui_url=os.environ.get("COMFYUI_URL", "http://comfyui:8188"),
                ollama_url=os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434"),
                llm_model=os.environ.get("OLLAMA_LLM_MODEL", "rocinnante"),
                strategy=os.environ.get("GPU_ARBITER_STRATEGY", "handoff"),
            )
        )
    return _arbiter
