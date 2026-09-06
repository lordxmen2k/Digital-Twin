"""Unit tests for image generation and understanding services.

These tests do NOT call the real MiniMax API. They use unittest.mock
to simulate the API responses, so the tests run fast and offline.

To run: cd backend && python -m pytest tests/test_image_services.py -v
"""
from __future__ import annotations

import io
import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Force test config BEFORE importing services
os.environ.setdefault("MINIMAX_API_KEY", "test-key-not-real")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("DATABASE_URL_SYNC", "postgresql+psycopg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-please-change-for-prod-32-chars")


# ----- Image Generation Tests -----

@pytest.mark.asyncio
async def test_image_gen_validates_prompt():
    """Empty prompt should raise ValueError."""
    from app.services.image_gen import ImageGenService

    svc = ImageGenService(storage_dir=Path(tempfile.mkdtemp()))
    with pytest.raises(ValueError, match="[Pp]rompt"):
        await svc.generate(prompt="")


@pytest.mark.asyncio
async def test_image_gen_validates_aspect_ratio():
    """Invalid aspect ratio should raise ValueError."""
    from app.services.image_gen import ImageGenService

    svc = ImageGenService(storage_dir=Path(tempfile.mkdtemp()))
    with pytest.raises(ValueError, match="aspect_ratio"):
        await svc.generate(prompt="a cat", aspect_ratio="99:1")


@pytest.mark.asyncio
async def test_image_gen_requires_api_key():
    """Without an API key, should raise RuntimeError."""
    from app.services.image_gen import ImageGenService

    svc = ImageGenService(storage_dir=Path(tempfile.mkdtemp()))
    svc.api_key = ""  # Force no key
    with pytest.raises(RuntimeError, match="MINIMAX_API_KEY"):
        await svc.generate(prompt="a cat")


@pytest.mark.asyncio
async def test_image_gen_success():
    """A successful API call should return a GeneratedImage with bytes."""
    from app.services.image_gen import ImageGenService

    # Mock the API responses
    fake_image_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100  # Fake PNG header
    fake_api_response = {
        "created": 1234567890,
        "data": [{"url": "https://fake.cdn/img.png"}],
        "base_resp": {"status_code": 0, "status_msg": "success"},
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        svc = ImageGenService(storage_dir=Path(tmpdir))

        # Patch httpx to return our fake response
        with patch("httpx.AsyncClient.post") as mock_post, \
             patch("httpx.AsyncClient.get") as mock_get, \
             patch("httpx.AsyncClient.__aenter__") as mock_aenter, \
             patch("httpx.AsyncClient.__aexit__") as mock_aexit:

            # Build mock response for POST
            mock_post_resp = MagicMock()
            mock_post_resp.json.return_value = fake_api_response
            mock_post_resp.raise_for_status = MagicMock()
            mock_post.return_value = mock_post_resp

            # Build mock response for GET (image download)
            mock_get_resp = MagicMock()
            mock_get_resp.content = fake_image_bytes
            mock_get_resp.raise_for_status = MagicMock()
            mock_get.return_value = mock_get_resp

            # Make httpx.AsyncClient work as async context manager
            mock_aenter.return_value = MagicMock(post=mock_post, get=mock_get)
            mock_aexit.return_value = None

            result = await svc.generate(prompt="a cat on a couch", aspect_ratio="1:1")

    assert result.image_bytes == fake_image_bytes
    assert result.mime_type == "image/png"
    assert result.aspect_ratio == "1:1"
    assert result.duration_ms > 0
    assert result.generation_id  # UUID assigned


@pytest.mark.asyncio
async def test_image_gen_handles_api_error():
    """API errors should be wrapped in RuntimeError."""
    from app.services.image_gen import ImageGenService

    fake_error = {
        "base_resp": {"status_code": 1001, "status_msg": "invalid api key"},
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        svc = ImageGenService(storage_dir=Path(tmpdir))

        with patch("httpx.AsyncClient.post") as mock_post, \
             patch("httpx.AsyncClient.__aenter__") as mock_aenter, \
             patch("httpx.AsyncClient.__aexit__") as mock_aexit:

            mock_resp = MagicMock()
            mock_resp.json.return_value = fake_error
            mock_resp.raise_for_status = MagicMock()
            mock_post.return_value = mock_resp

            mock_aenter.return_value = MagicMock(post=mock_post)
            mock_aexit.return_value = None

            with pytest.raises(RuntimeError, match="invalid api key"):
                await svc.generate(prompt="a cat")


# ----- Image Understanding Tests -----

@pytest.mark.asyncio
async def test_image_understand_validates_image_bytes():
    """Empty image should raise ValueError."""
    from app.services.image_understand import ImageUnderstandService

    svc = ImageUnderstandService()
    with pytest.raises(ValueError, match="image_bytes"):
        await svc.understand(image_bytes=b"", prompt="What's in this?")


@pytest.mark.asyncio
async def test_image_understand_validates_mime_type():
    """Unsupported MIME type should raise ValueError."""
    from app.services.image_understand import ImageUnderstandService

    svc = ImageUnderstandService()
    with pytest.raises(ValueError, match="mime_type"):
        await svc.understand(
            image_bytes=b"fake data",
            prompt="What's in this?",
            mime_type="image/bmp",  # Not supported
        )


@pytest.mark.asyncio
async def test_image_understand_validates_prompt():
    """Empty prompt should raise ValueError."""
    from app.services.image_understand import ImageUnderstandService

    svc = ImageUnderstandService()
    with pytest.raises(ValueError, match="prompt"):
        await svc.understand(image_bytes=b"fake data", prompt="")


@pytest.mark.asyncio
async def test_image_understand_requires_api_key():
    """Without an API key, should raise RuntimeError."""
    from app.services.image_understand import ImageUnderstandService

    svc = ImageUnderstandService()
    svc.api_key = ""
    with pytest.raises(RuntimeError, match="MINIMAX_API_KEY"):
        await svc.understand(image_bytes=b"fake data", prompt="What's in this?")


@pytest.mark.asyncio
async def test_image_understand_success():
    """A successful API call should return an ImageUnderstanding."""
    from app.services.image_understand import ImageUnderstandService

    fake_response = {
        "content": "A golden retriever sitting in a park on a sunny day.",
        "base_resp": {"status_code": 0, "status_msg": "success"},
    }

    svc = ImageUnderstandService()

    with patch("httpx.AsyncClient.post") as mock_post, \
         patch("httpx.AsyncClient.__aenter__") as mock_aenter, \
         patch("httpx.AsyncClient.__aexit__") as mock_aexit:

        mock_resp = MagicMock()
        mock_resp.json.return_value = fake_response
        mock_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_resp

        mock_aenter.return_value = MagicMock(post=mock_post)
        mock_aexit.return_value = None

        result = await svc.understand(
            image_bytes=b"\xff\xd8\xff\xe0" + b"\x00" * 50,  # Fake JPEG header
            prompt="Describe this photo in detail",
        )

    assert "golden retriever" in result.description
    assert result.duration_ms > 0
    assert result.prompt == "Describe this photo in detail"


@pytest.mark.asyncio
async def test_image_understand_handles_openai_compat_format():
    """Some MiniMax endpoints return OpenAI-style responses. Handle both."""
    from app.services.image_understand import ImageUnderstandService

    fake_response = {
        "choices": [
            {"message": {"content": "A beach at sunset with palm trees."}}
        ],
    }

    svc = ImageUnderstandService()

    with patch("httpx.AsyncClient.post") as mock_post, \
         patch("httpx.AsyncClient.__aenter__") as mock_aenter, \
         patch("httpx.AsyncClient.__aexit__") as mock_aexit:

        mock_resp = MagicMock()
        mock_resp.json.return_value = fake_response
        mock_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_resp

        mock_aenter.return_value = MagicMock(post=mock_post)
        mock_aexit.return_value = None

        result = await svc.understand(
            image_bytes=b"fake jpeg data",
            prompt="What's in this?",
        )

    assert "beach" in result.description


# ----- Image Trigger Heuristic Tests -----

def test_image_gen_triggers_recognized():
    """The trigger regex should catch obvious image requests."""
    from app.services.twin import IMAGE_GEN_TRIGGERS
    import re

    recognized = [
        "send me a pic",
        "Send me a picture",
        "show me a photo",
        "generate an image of a dog",
        "draw me a sunset",
        "what do you look like",
        "/image a cat",
        "can i see a picture of the beach",
        "make me a photo of a cat",
    ]
    for text in recognized:
        assert any(re.search(p, text.lower()) for p in IMAGE_GEN_TRIGGERS), \
            f"Should recognize: {text!r}"


def test_image_gen_triggers_reject_ambiguous():
    """Should NOT false-positive on normal conversation."""
    from app.services.twin import IMAGE_GEN_TRIGGERS
    import re

    rejected = [
        "hi how are you",
        "what's the weather",
        "I sent John a picture yesterday",
        "I took a photo of my dog",
        "remember when we talked about the beach?",
    ]
    for text in rejected:
        assert not any(re.search(p, text.lower()) for p in IMAGE_GEN_TRIGGERS), \
            f"Should NOT trigger on: {text!r}"


def test_aspect_ratio_picker():
    """The aspect ratio picker should pick the right ratio for different requests."""
    from app.services.twin import TwinService
    from app.services.llm import OllamaClient
    from app.services.voice_out import TTSService
    from app.services.memory import MemoryService
    from app.services.persona import PersonaService
    from app.services.search import SearchService

    # Build a minimal TwinService just to test _pick_aspect_ratio
    # (we don't need the deps to be real for this method)
    class FakeTwin:
        pass

    # We need a real TwinService instance, but we can pass None for deps
    # because _pick_aspect_ratio only uses regex
    twin_svc = TwinService.__new__(TwinService)
    twin_svc.settings = None

    # Portrait requests → 3:4
    assert twin_svc._pick_aspect_ratio("send me a selfie") == "3:4"
    assert twin_svc._pick_aspect_ratio("show me a portrait") == "3:4"
    assert twin_svc._pick_aspect_ratio("draw me a headshot") == "3:4"

    # Landscape requests → 16:9
    assert twin_svc._pick_aspect_ratio("show me a view of the mountains") == "16:9"
    assert twin_svc._pick_aspect_ratio("a beach scene") == "16:9"
    assert twin_svc._pick_aspect_ratio("city skyline") == "16:9"

    # Default → 1:1
    assert twin_svc._pick_aspect_ratio("a cat") == "1:1"
    assert twin_svc._pick_aspect_ratio("a coffee shop") == "1:1"
