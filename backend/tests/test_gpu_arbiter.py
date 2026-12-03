"""Tests for the GPU arbiter.

The arbiter is the piece that makes the role-play model and SDXL take
turns on a 12 GB card. Its job is to release one before the other is
loaded, and to WAIT for the release to actually happen -- if it does
not, the next load either fails with an out-of-memory error or silently
offloads the model to system RAM.

The HTTP layer is mocked with httpx's MockTransport so the sequencing
can be asserted exactly.
"""
from __future__ import annotations

import asyncio

import httpx
import pytest

from app.services.gpu_arbiter import GpuArbiter, GpuArbiterConfig


def _config(strategy: str = "handoff") -> GpuArbiterConfig:
    return GpuArbiterConfig(
        comfyui_url="http://comfyui:8188",
        ollama_url="http://ollama:11434",
        llm_model="rocinnante",
        strategy=strategy,
        timeout_s=2.0,
    )


class FakeWorld:
    """Records requests and lets the test drive the two pieces of state
    the arbiter cares about: is SDXL loaded, is the model resident."""

    def __init__(self, comfy_loaded: bool = True, model_resident: bool = True):
        self.comfy_loaded = comfy_loaded
        self.model_resident = model_resident
        self.requests: list[tuple[str, str]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, path))

        if path == "/free":
            self.comfy_loaded = False
            return httpx.Response(200)

        if path == "/system_stats":
            torch_gib = 6.34 if self.comfy_loaded else 0.03
            return httpx.Response(
                200,
                json={
                    "devices": [
                        {
                            "name": "cuda:0",
                            "type": "cuda",
                            "index": 0,
                            "vram_total": 12878086144,
                            "vram_free": 5004943842,
                            "torch_vram_total": int(torch_gib * 1024**3),
                            "torch_vram_free": 302080482,
                        }
                    ]
                },
            )

        if path == "/api/ps":
            models = []
            if self.model_resident:
                models.append(
                    {"name": "rocinnante:latest", "size": 9110000000, "size_vram": 9110000000}
                )
            return httpx.Response(200, json={"models": models})

        if path == "/api/generate":
            # An empty generate with keep_alive 0 is Ollama's unload.
            if request.read() and b'"keep_alive":0' in request.read().replace(b" ", b""):
                self.model_resident = False
            return httpx.Response(200, json={"model": "rocinnante", "response": ""})

        return httpx.Response(404)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


def _arbiter(world: FakeWorld, strategy: str = "handoff") -> GpuArbiter:
    return GpuArbiter(_config(strategy), client=world.client())


class TestFreeComfyui:
    @pytest.mark.asyncio
    async def test_releases_sdxl_and_waits_for_the_release(self):
        world = FakeWorld(comfy_loaded=True)
        arb = _arbiter(world)
        ok = await arb.free_comfyui()
        assert ok is True
        assert world.comfy_loaded is False
        assert ("POST", "/free") in world.requests
        # It must have polled /system_stats to confirm the release.
        assert ("GET", "/system_stats") in world.requests

    @pytest.mark.asyncio
    async def test_reports_failure_when_comfyui_is_down(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        arb = GpuArbiter(_config(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        assert await arb.free_comfyui() is False

    @pytest.mark.asyncio
    async def test_reports_failure_when_the_pool_never_drops(self):
        """A ComfyUI that answers but never releases must not hang us."""
        world = FakeWorld(comfy_loaded=True)

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/free":
                return httpx.Response(200)
            if request.url.path == "/system_stats":
                return httpx.Response(
                    200,
                    json={
                        "devices": [
                            {
                                "torch_vram_total": int(6.34 * 1024**3),
                                "torch_vram_free": 0,
                                "vram_total": 12878086144,
                                "vram_free": 0,
                            }
                        ]
                    },
                )
            return httpx.Response(404)

        arb = GpuArbiter(_config(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        assert await arb.free_comfyui() is False


class TestUnloadLlm:
    @pytest.mark.asyncio
    async def test_unloads_the_model_and_waits_for_it_to_go(self):
        world = FakeWorld(model_resident=True)
        arb = _arbiter(world)
        ok = await arb.unload_llm()
        assert ok is True
        assert world.model_resident is False
        assert ("POST", "/api/generate") in world.requests

    @pytest.mark.asyncio
    async def test_reports_failure_when_ollama_is_down(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        arb = GpuArbiter(_config(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        assert await arb.unload_llm() is False


class TestAcquireLlm:
    @pytest.mark.asyncio
    async def test_leaves_sdxl_alone_when_the_model_is_already_resident(self):
        """Unloading SDXL for nothing would cost seconds every turn."""
        world = FakeWorld(comfy_loaded=True, model_resident=True)
        arb = _arbiter(world)
        await arb.acquire_llm()
        assert ("POST", "/free") not in world.requests
        assert world.comfy_loaded is True

    @pytest.mark.asyncio
    async def test_releases_sdxl_when_the_model_is_not_resident(self):
        world = FakeWorld(comfy_loaded=True, model_resident=False)
        arb = _arbiter(world)
        await arb.acquire_llm()
        assert ("POST", "/free") in world.requests
        assert world.comfy_loaded is False


class TestAcquireImages:
    @pytest.mark.asyncio
    async def test_handoff_strategy_unloads_the_model(self):
        world = FakeWorld(comfy_loaded=False, model_resident=True)
        arb = _arbiter(world, strategy="handoff")
        await arb.acquire_images()
        assert world.model_resident is False

    @pytest.mark.asyncio
    async def test_keep_strategy_leaves_the_model_alone(self):
        world = FakeWorld(comfy_loaded=False, model_resident=True)
        arb = _arbiter(world, strategy="keep")
        await arb.acquire_images()
        assert world.model_resident is True
        assert ("POST", "/api/generate") not in world.requests


class TestReleaseImages:
    @pytest.mark.asyncio
    async def test_gives_the_card_back(self):
        world = FakeWorld(comfy_loaded=True, model_resident=False)
        arb = _arbiter(world)
        await arb.release_images()
        assert world.comfy_loaded is False

    @pytest.mark.asyncio
    async def test_warms_the_model_up_in_the_background(self):
        """The next message usually comes seconds later, so the reload
        should already be under way."""
        world = FakeWorld(comfy_loaded=False, model_resident=False)
        arb = _arbiter(world)
        await arb.release_images()
        await asyncio.sleep(0.2)
        assert ("POST", "/api/generate") in world.requests


class TestConcurrency:
    @pytest.mark.asyncio
    async def test_llm_and_image_slots_do_not_overlap(self):
        """A background memory extraction must not race an image
        generation -- both would try to load a model at once."""
        world = FakeWorld(comfy_loaded=True, model_resident=True)
        arb = _arbiter(world)

        active = 0
        max_active = 0
        order: list[str] = []

        async def do_llm():
            nonlocal active, max_active
            async with arb.llm_slot():
                active += 1
                max_active = max(max_active, active)
                order.append("llm-body")
                await asyncio.sleep(0.05)
                active -= 1

        async def do_img():
            nonlocal active, max_active
            async with arb.image_slot():
                active += 1
                max_active = max(max_active, active)
                order.append("img-body")
                await asyncio.sleep(0.05)
                active -= 1

        await asyncio.gather(do_llm(), do_img())
        assert max_active == 1, f"slots overlapped: {order}"
        assert set(order) == {"llm-body", "img-body"}

    @pytest.mark.asyncio
    async def test_image_slot_releases_even_if_the_body_raises(self):
        """A failed generation must not leave SDXL holding the card."""
        world = FakeWorld(comfy_loaded=True, model_resident=True)
        arb = _arbiter(world)

        with pytest.raises(RuntimeError):
            async with arb.image_slot():
                raise RuntimeError("generation blew up")

        assert world.comfy_loaded is False
