"""Unified TTS facade.

Picks between MiniMax (cloud) and Piper (local) at runtime based on
TTS_PROVIDER env var. The interface matches what callers expect:

  await tts.synthesize(text, voice_id, ...) -> bytes
  await tts.synthesize_cached(text, voice_id, cache_key) -> bytes
  tts.list_voices() -> list[dict]

Adding more providers later (Coqui, F5-TTS) means implementing the same
interface and registering here.
"""
from __future__ import annotations

from typing import Any

import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


class UnifiedTTS:
    """Routes TTS calls to MiniMax or Piper based on configuration.

    With provider="auto", tries MiniMax first and falls back to Piper on
    any error (network failure, auth error, rate limit, etc.). Useful for
    privacy-sensitive deployments where you want cloud quality by default
    but local fallback if the cloud is unreachable.
    """

    def __init__(self):
        self._provider = get_settings().tts_provider.lower()
        self._minimax = None
        self._piper = None
        # Validate provider name
        if self._provider not in ("minimax", "piper", "auto"):
            raise ValueError(
                f"Invalid TTS_PROVIDER: {self._provider!r}. "
                "Must be 'minimax', 'piper', or 'auto'."
            )

    def _get_minimax(self):
        if self._minimax is None:
            from app.services.voice_out import TTSService

            self._minimax = TTSService()
        return self._minimax

    def _get_piper(self):
        if self._piper is None:
            from app.services.piper_tts import get_piper_tts

            self._piper = get_piper_tts()
        return self._piper

    async def synthesize(self, text: str, voice_id: str, **kwargs: Any) -> bytes:
        """Synthesize text to audio bytes. Returns WAV (Piper) or MP3 (MiniMax)."""
        if self._provider == "piper":
            return await self._get_piper().synthesize(text, voice_id, **kwargs)

        if self._provider == "minimax":
            return await self._get_minimax().synthesize(text, voice_id, **kwargs)

        # auto: try MiniMax first, fall back to Piper
        try:
            return await self._get_minimax().synthesize(text, voice_id, **kwargs)
        except Exception as e:
            logger.warning(
                "tts_minimax_failed_falling_back_to_piper",
                voice_id=voice_id,
                error=str(e),
            )
            return await self._get_piper().synthesize(text, voice_id, **kwargs)

    async def synthesize_cached(
        self, text: str, voice_id: str, cache_key: str, **kwargs: Any
    ) -> bytes:
        if self._provider == "piper":
            return await self._get_piper().synthesize_cached(text, voice_id, cache_key)

        if self._provider == "minimax":
            return await self._get_minimax().synthesize_cached(text, voice_id, cache_key)

        # auto
        try:
            return await self._get_minimax().synthesize_cached(
                text, voice_id, cache_key, **kwargs
            )
        except Exception as e:
            logger.warning(
                "tts_minimax_cached_failed_falling_back_to_piper",
                voice_id=voice_id,
                cache_key=cache_key,
                error=str(e),
            )
            return await self._get_piper().synthesize_cached(text, voice_id, cache_key)

    def list_voices(self) -> list[dict]:
        """Return the voices available from the active provider.

        For 'auto' mode, returns MiniMax voices (the primary). Piper voices
        are still accessible by passing a Piper voice_id to synthesize().
        """
        if self._provider == "piper":
            return self._get_piper().list_voices()
        return self._get_minimax().list_voices()

    @property
    def provider(self) -> str:
        return self._provider


# Singleton
_tts: UnifiedTTS | None = None


def get_tts() -> UnifiedTTS:
    global _tts
    if _tts is None:
        _tts = UnifiedTTS()
    return _tts
