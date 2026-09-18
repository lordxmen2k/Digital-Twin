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

import re
from typing import Any

import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


def clean_for_tts(text: str) -> str:
    """Strip markdown and other TTS-hostile formatting from text.

    LLMs (especially chatty ones like Dolphin-Mistral) often wrap
    output in markdown: **bold**, *italic*, `code`, [links](url),
    etc. TTS engines read these literally as "asterisk asterisk
    bold asterisk asterisk" which sounds awful.

    This strips:
      - **bold** and *italic* markers (keep the inner text)
      - `code` markers (keep inner text)
      - [link text](url) -> link text
      - # headers -> text
      - bullet markers (* at line start)
      - emoji-as-asterisk (e.g., *shrug* -> shrug)
    """
    if not text:
        return text

    # Remove **bold** -> inner text (greedy on **)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    # Remove *italic* -> inner text (non-greedy, single asterisks not in word)
    text = re.sub(r"(?<!\w)\*([^*\n]+?)\*(?!\w)", r"\1", text)
    # Remove `code` -> inner text
    text = re.sub(r"`([^`]+?)`", r"\1", text)
    # Convert [text](url) to text
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    # Remove leading # headers
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    # Remove leading bullet markers (- or * or + at line start)
    text = re.sub(r"^[\s]*[-*+]\s+", "", text, flags=re.MULTILINE)
    # Collapse multiple newlines into one pause
    text = re.sub(r"\n{3,}", ".\n\n", text)
    return text.strip()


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
        # Strip markdown before sending to TTS — engines read "*word*"
        # literally as "asterisk word asterisk".
        text = clean_for_tts(text)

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


# ── Provider voice defaults (used when user hasn't picked yet) ───────────────
# These match the first voice in each provider's catalog so new users get
# a working voice immediately.
DEFAULT_VOICES = {
    "piper": ("en_US-amy-medium", "Amy (US, female, friendly)"),
    "minimax": ("English_Trustworth_Man", "Trustworthy Man"),
}


def resolve_voice_for_provider(twin, provider: str) -> tuple[str, str]:
    """Return (voice_id, voice_name) to use for the given provider.

    Looks at the twin's per-provider column first. Falls back to the
    default voice for that provider if the column is NULL. Falls back
    to the twin's current_voice_id (legacy) if even that's missing.

    Args:
        twin: a Twin ORM instance (any attribute access works)
        provider: 'piper' or 'minimax'

    Returns:
        (voice_id, voice_name) tuple
    """
    # 1. Try per-provider column
    if provider == "piper":
        voice_id = getattr(twin, "piper_voice_id", None)
        voice_name = getattr(twin, "piper_voice_name", None)
    elif provider == "minimax":
        voice_id = getattr(twin, "minimax_voice_id", None)
        voice_name = getattr(twin, "minimax_voice_name", None)
    else:
        voice_id = None
        voice_name = None

    if voice_id:
        return voice_id, voice_name or voice_id

    # 2. Fall back to per-provider default
    if provider in DEFAULT_VOICES:
        return DEFAULT_VOICES[provider]

    # 3. Last resort: legacy current_voice_id (probably a MiniMax ID)
    return getattr(twin, "current_voice_id", DEFAULT_VOICES["piper"][0]), \
           getattr(twin, "current_voice_name", DEFAULT_VOICES["piper"][1])
