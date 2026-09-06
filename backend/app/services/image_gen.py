"""MiniMax image generation service.

Uses the MiniMax /v1/image_generation endpoint (model: image-01).
Supports both text-to-image and image-to-image (with a reference).

This is the "send me a picture of where you are" feature. The twin's
system prompt instructs it to call this service when the user asks for
a picture, and the orchestrator wires it up so the bot can send the
generated image back via Telegram sendPhoto.

API docs: https://platform.minimax.io/docs/api-reference/image-generation-t2i

Pricing: ~$0.04 per image at 1024x1024 (varies by resolution).
"""
from __future__ import annotations

import asyncio
import io
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx
import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


# MiniMax image generation endpoint (overseas/global)
# For Mainland China use https://api.minimaxi.chat/v1/image_generation
MINIMAX_IMAGE_GEN_URL = "https://api.minimax.io/v1/image_generation"


# Available aspect ratios (MiniMax supported)
VALID_ASPECT_RATIOS = {
    "1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "21:9", "9:21",
}

# Available sizes (MiniMax supported)
VALID_SIZES = {
    "1024x1024", "1280x720", "720x1280", "1024x768", "768x1024",
    "1280x800", "800x1280", "1280x960", "960x1280",
}

# Default aspect ratio for casual photo-style images
DEFAULT_ASPECT_RATIO = "1:1"


@dataclass
class GeneratedImage:
    """Result of a successful image generation call."""
    image_bytes: bytes
    mime_type: str  # Always "image/png" for MiniMax
    prompt: str
    aspect_ratio: str
    size: str
    generation_id: str  # UUID for our own tracking
    duration_ms: int
    saved_path: Path | None = None  # If we persisted it to disk


class ImageGenService:
    """Generate images via MiniMax image-01 model."""

    def __init__(self, storage_dir: Path | None = None):
        self.settings = get_settings()
        self.api_key = self.settings.minimax_api_key
        self.base_url = getattr(self.settings, "minimax_image_gen_url", MINIMAX_IMAGE_GEN_URL)
        self.model = getattr(self.settings, "minimax_image_model", "image-01")
        self.storage_dir = storage_dir or Path(getattr(
            self.settings, "minimax_image_storage_dir", "./data/generated_images"
        ))
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = 60.0  # Image gen can be slow on first call

    async def generate(
        self,
        prompt: str,
        aspect_ratio: str = DEFAULT_ASPECT_RATIO,
        reference_image_bytes: bytes | None = None,
        save: bool = True,
    ) -> GeneratedImage:
        """Generate an image from a text prompt.

        Args:
            prompt: What to draw. Be descriptive (style, lighting, composition).
            aspect_ratio: One of VALID_ASPECT_RATIOS. Defaults to 1:1.
            reference_image_bytes: Optional reference image (for I2I, e.g. "me at the beach").
                If provided, the result preserves the subject's identity.
            save: Whether to save the image to disk. Default True.

        Returns:
            GeneratedImage with bytes and optional saved_path.

        Raises:
            ValueError: If aspect_ratio is invalid or prompt is empty.
            RuntimeError: If the API call fails.
        """
        prompt = prompt.strip()
        if not prompt:
            raise ValueError("Prompt cannot be empty")
        if aspect_ratio not in VALID_ASPECT_RATIOS:
            raise ValueError(
                f"Invalid aspect_ratio '{aspect_ratio}'. "
                f"Valid: {sorted(VALID_ASPECT_RATIOS)}"
            )
        if not self.api_key:
            raise RuntimeError(
                "MINIMAX_API_KEY is not set. Get one from https://platform.minimax.io"
            )

        # Build the request payload
        # MiniMax accepts either `prompt` alone or `prompt` + `image` (base64 of reference)
        payload: dict = {
            "model": self.model,
            "prompt": prompt,
            "aspect_ratio": aspect_ratio,
            "n": 1,
            "response_format": "url",  # Get a URL, then download. We could use "b64_json" too.
        }
        if reference_image_bytes:
            import base64
            payload["subject_reference"] = [
                base64.b64encode(reference_image_bytes).decode("ascii")
            ]
            logger.info("image_gen_i2i_requested", prompt_len=len(prompt), has_ref=True)

        # Aspect ratio maps to size (MiniMax auto-selects closest valid size)
        size = self._aspect_to_size(aspect_ratio)
        if size:
            payload["size"] = size

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        logger.info(
            "image_gen_request",
            prompt_len=len(prompt),
            aspect_ratio=aspect_ratio,
            size=size,
        )

        t0 = time.monotonic()
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                r = await client.post(self.base_url, json=payload, headers=headers)
                r.raise_for_status()
            except httpx.HTTPStatusError as e:
                logger.error(
                    "image_gen_http_error",
                    status=e.response.status_code,
                    body=e.response.text[:500],
                )
                raise RuntimeError(
                    f"MiniMax image gen failed: HTTP {e.response.status_code} — {e.response.text[:200]}"
                ) from e
            except Exception as e:
                logger.error("image_gen_failed", error=str(e))
                raise RuntimeError(f"MiniMax image gen failed: {e}") from e

        data = r.json()
        duration_ms = int((time.monotonic() - t0) * 1000)

        # Parse the response. Format:
        # { "created": ..., "data": [{"url": "https://..."}, ...], "base_resp": {...} }
        base_resp = data.get("base_resp", {})
        if base_resp.get("status_code", 0) != 0:
            raise RuntimeError(
                f"MiniMax image gen error: {base_resp.get('status_msg', 'unknown')}"
            )

        images = data.get("data", [])
        if not images:
            raise RuntimeError(f"MiniMax image gen returned no images: {data}")

        first = images[0]
        image_url = first.get("url")
        b64_data = first.get("b64_json")
        if not image_url and not b64_data:
            raise RuntimeError(f"MiniMax image gen returned no url/b64: {data}")

        # Download the image
        if image_url:
            async with httpx.AsyncClient(timeout=30.0) as client:
                img_resp = await client.get(image_url)
                img_resp.raise_for_status()
                image_bytes = img_resp.content
        else:
            import base64
            image_bytes = base64.b64decode(b64_data)

        gen_id = str(uuid.uuid4())
        saved_path: Path | None = None

        if save:
            saved_path = await self._save_to_disk(gen_id, image_bytes, prompt)

        logger.info(
            "image_gen_success",
            duration_ms=duration_ms,
            bytes=len(image_bytes),
            saved=str(saved_path) if saved_path else None,
        )

        return GeneratedImage(
            image_bytes=image_bytes,
            mime_type="image/png",
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            size=size or "1024x1024",
            generation_id=gen_id,
            duration_ms=duration_ms,
            saved_path=saved_path,
        )

    async def _save_to_disk(
        self, generation_id: str, image_bytes: bytes, prompt: str
    ) -> Path:
        """Persist a generated image to local disk with a manifest sidecar."""
        # Filename: <timestamp>_<uuid8>.png
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        uuid8 = generation_id[:8]
        filename = f"{ts}_{uuid8}.png"
        path = self.storage_dir / filename

        # Write image
        path.write_bytes(image_bytes)

        # Write sidecar with prompt + metadata (for the gallery later)
        meta_path = path.with_suffix(".json")
        import json
        meta_path.write_text(json.dumps({
            "generation_id": generation_id,
            "prompt": prompt,
            "filename": filename,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "size_bytes": len(image_bytes),
        }, indent=2))

        return path

    def _aspect_to_size(self, aspect_ratio: str) -> str | None:
        """Map a MiniMax aspect ratio to a sensible default size."""
        mapping = {
            "1:1": "1024x1024",
            "16:9": "1280x720",
            "9:16": "720x1280",
            "4:3": "1024x768",
            "3:4": "768x1024",
            "3:2": "1024x682",
            "2:3": "682x1024",
            "21:9": "1280x549",
            "9:21": "549x1280",
        }
        return mapping.get(aspect_ratio)


# Convenience singleton
_default_service: ImageGenService | None = None


def get_image_gen_service() -> ImageGenService:
    """Get the default image gen service (singleton)."""
    global _default_service
    if _default_service is None:
        _default_service = ImageGenService()
    return _default_service
