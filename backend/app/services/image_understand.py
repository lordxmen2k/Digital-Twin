"""MiniMax image understanding service.

Uses the MiniMax /v1/coding_plan/vlm endpoint (model: MiniMax-VL-01) to
analyze an image and answer a prompt about it.

This is the "I sent a photo and my twin reacts to what they see" feature.
When a user sends a photo to the Telegram bot, this service describes it
in a context-aware way, and the twin orchestrator uses that description
as part of the conversation context.

API docs: https://platform.minimax.io/docs/guides/models-intro (M3 VLM section)

Pricing: ~$0.01-0.03 per image understanding call.
"""
from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


# MiniMax VLM endpoint (overseas/global)
# For Mainland China use https://api.minimaxi.chat/v1/coding_plan/vlm
MINIMAX_VLM_URL = "https://api.minimax.io/v1/coding_plan/vlm"


# Supported image formats (per MiniMax docs)
SUPPORTED_MIME_TYPES = {
    "image/jpeg", "image/jpg", "image/png", "image/webp",
}

# Default model
DEFAULT_VLM_MODEL = "MiniMax-VL-01"


@dataclass
class ImageUnderstanding:
    """Result of an image understanding call."""
    description: str  # The natural-language response from the VLM
    model: str
    prompt: str  # What we asked the VLM
    duration_ms: int
    # Optional: structured metadata extracted from the description
    detected_objects: list[str] | None = None
    detected_text: str | None = None  # OCR if asked


class ImageUnderstandService:
    """Analyze images via MiniMax VLM (vision-language model)."""

    def __init__(self):
        self.settings = get_settings()
        self.api_key = self.settings.minimax_api_key
        self.base_url = getattr(self.settings, "minimax_vlm_url", MINIMAX_VLM_URL)
        self.model = getattr(self.settings, "minimax_vlm_model", DEFAULT_VLM_MODEL)
        self.timeout = 60.0  # Vision can be slow on big images
        self.max_image_bytes = 20 * 1024 * 1024  # 20MB cap

    async def understand(
        self,
        image_bytes: bytes,
        prompt: str,
        mime_type: str = "image/jpeg",
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> ImageUnderstanding:
        """Analyze an image and answer a prompt about it.

        Args:
            image_bytes: The raw image data (JPEG, PNG, or WebP).
            prompt: What to ask about the image. Should be specific and
                context-aware (e.g. "Describe this photo as if you're a
                friend looking at it. What stands out? What would you say?").
            mime_type: One of SUPPORTED_MIME_TYPES. Default JPEG.
            max_tokens: Max output length. Default 1024.
            temperature: Sampling temp. Default 0.7 (a bit of variety in descriptions).

        Returns:
            ImageUnderstanding with the description and metadata.

        Raises:
            ValueError: If image is empty or mime_type is unsupported.
            RuntimeError: If the API call fails.
        """
        if not image_bytes:
            raise ValueError("image_bytes cannot be empty")
        if mime_type not in SUPPORTED_MIME_TYPES:
            raise ValueError(
                f"Unsupported mime_type '{mime_type}'. "
                f"Supported: {sorted(SUPPORTED_MIME_TYPES)}"
            )
        if not self.api_key:
            raise RuntimeError(
                "MINIMAX_API_KEY is not set. Get one from https://platform.minimax.io"
            )
        if len(image_bytes) > self.max_image_bytes:
            raise ValueError(
                f"Image too large ({len(image_bytes)} bytes, max {self.max_image_bytes})"
            )

        prompt = prompt.strip()
        if not prompt:
            raise ValueError("prompt cannot be empty")

        # Build the request. MiniMax VLM endpoint accepts:
        # {
        #   "prompt": "What's in this image?",
        #   "image_url": "data:image/jpeg;base64,..."
        # }
        b64 = base64.b64encode(image_bytes).decode("ascii")
        data_url = f"data:{mime_type};base64,{b64}"

        payload = {
            "prompt": prompt,
            "image_url": data_url,
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        # Some MiniMax VLM endpoints support extra params; include them conditionally
        # to maintain compat across model versions.
        if "VL-01" in self.model or "M3" in self.model:
            payload["max_tokens"] = max_tokens
            payload["temperature"] = temperature

        logger.info(
            "image_understand_request",
            prompt_len=len(prompt),
            image_bytes=len(image_bytes),
            model=self.model,
        )

        t0 = time.monotonic()
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                r = await client.post(self.base_url, json=payload, headers=headers)
                r.raise_for_status()
            except httpx.HTTPStatusError as e:
                logger.error(
                    "image_understand_http_error",
                    status=e.response.status_code,
                    body=e.response.text[:500],
                )
                raise RuntimeError(
                    f"MiniMax VLM failed: HTTP {e.response.status_code} — {e.response.text[:200]}"
                ) from e
            except Exception as e:
                logger.error("image_understand_failed", error=str(e))
                raise RuntimeError(f"MiniMax VLM failed: {e}") from e

        data = r.json()
        duration_ms = int((time.monotonic() - t0) * 1000)

        # Parse the response. Format may be:
        # { "content": "...", "base_resp": {...} }
        # or OpenAI-compatible: { "choices": [{"message": {"content": "..."}}] }
        base_resp = data.get("base_resp", {})
        if base_resp.get("status_code", 0) not in (0, None):
            raise RuntimeError(
                f"MiniMax VLM error: {base_resp.get('status_msg', 'unknown')}"
            )

        description = (
            data.get("content")
            or data.get("text")
            or (data.get("choices", [{}])[0].get("message", {}).get("content", ""))
        )
        if not description:
            raise RuntimeError(f"MiniMax VLM returned empty content: {data}")

        description = description.strip()

        # Heuristic extraction: pull out text in quotes (likely OCR) and quoted objects
        detected_text = None
        detected_objects: list[str] = []
        # Simple heuristic: if the description mentions "text that says" or "sign that reads"
        lower = description.lower()
        if "text that says" in lower or "text that reads" in lower or " sign " in lower:
            import re
            m = re.search(r'"([^"]{2,50})"', description)
            if m:
                detected_text = m.group(1)

        logger.info(
            "image_understand_success",
            duration_ms=duration_ms,
            response_len=len(description),
        )

        return ImageUnderstanding(
            description=description,
            model=self.model,
            prompt=prompt,
            duration_ms=duration_ms,
            detected_objects=detected_objects or None,
            detected_text=detected_text,
        )

    async def understand_from_url(
        self,
        image_url: str,
        prompt: str,
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> ImageUnderstanding:
        """Analyze an image from a URL (downloads it first)."""
        if not image_url:
            raise ValueError("image_url cannot be empty")
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(image_url)
            r.raise_for_status()
            image_bytes = r.content
            content_type = r.headers.get("content-type", "image/jpeg").split(";")[0].strip()
            if content_type not in SUPPORTED_MIME_TYPES:
                content_type = "image/jpeg"
        return await self.understand(
            image_bytes=image_bytes,
            prompt=prompt,
            mime_type=content_type,
            max_tokens=max_tokens,
            temperature=temperature,
        )


# Convenience singleton
_default_service: ImageUnderstandService | None = None


def get_image_understand_service() -> ImageUnderstandService:
    """Get the default image understanding service (singleton)."""
    global _default_service
    if _default_service is None:
        _default_service = ImageUnderstandService()
    return _default_service
