"""Unified TTS facade.

Picks between MiniMax (cloud) and Kokoro (local) at runtime based on
TTS_PROVIDER env var. The interface matches what callers expect:

  await tts.synthesize(text, voice_id, ...) -> bytes
  await tts.synthesize_cached(text, voice_id, cache_key) -> bytes
  tts.list_voices() -> list[dict]

Adding more providers later (Coqui, F5-TTS) means implementing the same
interface and registering here.
"""
from __future__ import annotations

import re
import time
from typing import Any

import structlog

from app.core.config import get_settings
from app.services.voice_out import MiniMaxAccountError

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
    """Routes TTS calls to MiniMax or Kokoro based on configuration.

    With provider="auto", tries MiniMax first and falls back to Kokoro on
    any error (network failure, auth error, rate limit, etc.). Useful for
    privacy-sensitive deployments where you want cloud quality by default
    but local fallback if the cloud is unreachable.
    """

    def __init__(self):
        self._provider = get_settings().tts_provider.lower()
        self._minimax = None
        self._kokoro = None
        # Circuit breaker for the MiniMax provider. When the account
        # reports it cannot pay, every message would otherwise fire a
        # fresh doomed request (and the TTS path generates several takes
        # per message). The breaker opens for a cooldown and then
        # re-probes on its own, so topping up the account needs no
        # config change and no restart.
        self._minimax_blocked_until: float = 0.0
        self._minimax_block_reason: str = ""
        # "piper" is the old name for the local engine. It is accepted so
        # an existing .env does not break, but it now means Kokoro.
        if self._provider == "piper":
            logger.warning(
                "tts_provider_piper_is_legacy",
                hint=(
                    "TTS_PROVIDER=piper is a legacy alias. The local engine is "
                    "Kokoro now -- use TTS_PROVIDER=kokoro."
                ),
            )
            self._provider = "kokoro"
        # Validate provider name
        if self._provider not in ("minimax", "kokoro", "auto"):
            raise ValueError(
                f"Invalid TTS_PROVIDER: {self._provider!r}. "
                "Must be 'minimax', 'kokoro', or 'auto'."
            )

    def _get_minimax(self):
        if self._minimax is None:
            from app.services.voice_out import TTSService

            self._minimax = TTSService()
        return self._minimax

    def _get_kokoro(self):
        if self._kokoro is None:
            from app.services.kokoro_tts import get_kokoro_tts

            self._kokoro = get_kokoro_tts()
        return self._kokoro

    async def synthesize(
        self, text: str, voice_id: str, fallback_voice_id: str | None = None, **kwargs: Any
    ) -> bytes:
        """Synthesize text to audio bytes. Returns WAV (Kokoro) or MP3 (MiniMax).

        Args:
            text: text to speak
            voice_id: voice for the ACTIVE provider
            fallback_voice_id: voice for the fallback provider. Only used in
                "auto" mode when MiniMax fails. Must be a valid voice for
                that provider — passing a MiniMax voice id to Kokoro raises
                "Unknown Kokoro voice".
        """
        # Strip markdown before sending to TTS — engines read "*word*"
        # literally as "asterisk word asterisk".
        text = clean_for_tts(text)

        if self._provider == "kokoro":
            return await self._get_kokoro().synthesize(text, voice_id, **kwargs)

        if self._provider == "minimax":
            return await self._get_minimax().synthesize(text, voice_id, **kwargs)

        # auto: try MiniMax first, fall back to Kokoro
        fb_voice = self._resolve_fallback_voice(voice_id, fallback_voice_id)

        if self._minimax_is_blocked():
            logger.debug(
                "tts_minimax_circuit_open_using_kokoro",
                voice_id=voice_id,
                fallback_voice_id=fb_voice,
                reason=self._minimax_block_reason,
            )
            return await self._get_kokoro().synthesize(text, fb_voice, **kwargs)

        try:
            return await self._get_minimax().synthesize(text, voice_id, **kwargs)
        except MiniMaxAccountError as e:
            # The account cannot pay. Do not retry this on every message --
            # open the breaker and use the local voice until it re-probes.
            self._block_minimax(f"{e.status_code} {e.message}")
            return await self._get_kokoro().synthesize(text, fb_voice, **kwargs)
        except Exception as e:
            logger.warning(
                "tts_minimax_failed_falling_back_to_kokoro",
                voice_id=voice_id,
                fallback_voice_id=fb_voice,
                error=str(e),
            )
            return await self._get_kokoro().synthesize(text, fb_voice, **kwargs)

    async def synthesize_cached(
        self,
        text: str,
        voice_id: str,
        cache_key: str,
        fallback_voice_id: str | None = None,
        **kwargs: Any,
    ) -> bytes:
        if self._provider == "kokoro":
            return await self._get_kokoro().synthesize_cached(text, voice_id, cache_key)

        if self._provider == "minimax":
            return await self._get_minimax().synthesize_cached(text, voice_id, cache_key)

        # auto
        fb_voice = self._resolve_fallback_voice(voice_id, fallback_voice_id)

        if self._minimax_is_blocked():
            logger.debug(
                "tts_minimax_circuit_open_using_kokoro",
                voice_id=voice_id,
                fallback_voice_id=fb_voice,
                reason=self._minimax_block_reason,
            )
            return await self._get_kokoro().synthesize_cached(text, fb_voice, cache_key)

        try:
            return await self._get_minimax().synthesize_cached(
                text, voice_id, cache_key, **kwargs
            )
        except MiniMaxAccountError as e:
            self._block_minimax(f"{e.status_code} {e.message}")
            return await self._get_kokoro().synthesize_cached(text, fb_voice, cache_key)
        except Exception as e:
            logger.warning(
                "tts_minimax_cached_failed_falling_back_to_kokoro",
                voice_id=voice_id,
                fallback_voice_id=fb_voice,
                cache_key=cache_key,
                error=str(e),
            )
            return await self._get_kokoro().synthesize_cached(text, fb_voice, cache_key)

    def _minimax_is_blocked(self) -> bool:
        """True while the MiniMax circuit breaker is open."""
        return time.monotonic() < self._minimax_blocked_until

    def _block_minimax(self, reason: str) -> None:
        """Open the MiniMax circuit breaker for the configured cooldown."""
        cooldown = get_settings().minimax_balance_cooldown_seconds
        self._minimax_blocked_until = time.monotonic() + cooldown
        self._minimax_block_reason = reason
        logger.warning(
            "minimax_circuit_breaker_opened",
            reason=reason,
            cooldown_seconds=cooldown,
            hint=(
                "MiniMax reports the account cannot pay (1008/2053/2057/2067). "
                "Using the local Kokoro voice until the cooldown expires; the "
                "cloud voice comes back automatically if credit has been added."
            ),
        )

    def reset_minimax_breaker(self) -> None:
        """Close the breaker and probe MiniMax again on the next call."""
        self._minimax_blocked_until = 0.0
        self._minimax_block_reason = ""

    @property
    def minimax_state(self) -> str:
        """Human-readable state of the MiniMax provider."""
        remaining = self._minimax_blocked_until - time.monotonic()
        if remaining > 0:
            return f"out of credit (retry in {int(remaining)}s)"
        return "ok"

    def _resolve_fallback_voice(
        self, voice_id: str, fallback_voice_id: str | None
    ) -> str:
        """Pick a voice Kokoro can actually load.

        The caller's ``voice_id`` belongs to the ACTIVE provider (MiniMax in
        "auto" mode). Kokoro has its own voice catalogue, so a MiniMax id like
        "English_Upbeat_Woman" would make Kokoro raise
        "Unknown Kokoro voice". Priority:

          1. the caller-supplied fallback voice, if Kokoro knows it
          2. the active voice, if it happens to be a Kokoro voice
          3. Kokoro's default
        """
        from app.services.kokoro_tts import DEFAULT_VOICES as KOKORO_VOICES

        kokoro_ids = {v["id"] for v in KOKORO_VOICES}
        if fallback_voice_id and fallback_voice_id in kokoro_ids:
            return fallback_voice_id
        if voice_id in kokoro_ids:
            return voice_id
        return DEFAULT_VOICES["kokoro"][0]

    def list_voices(self) -> list[dict]:
        """Return the voices available from the active provider.

        For 'auto' mode, returns MiniMax voices (the primary). Kokoro voices
        are still accessible by passing a Kokoro voice_id to synthesize().
        """
        if self._provider == "kokoro":
            return self._get_kokoro().list_voices()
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
# a working voice immediately. Both defaults are FEMALE — the twin speaks
# with a female voice unless the user picks another one in /voice.
DEFAULT_VOICES = {
    "kokoro": ("af_heart", "Heart (US, female, warm)"),
    "minimax": ("English_Upbeat_Woman", "Upbeat Woman"),
}


def resolve_voice_for_provider(twin, provider: str) -> tuple[str, str]:
    """Return (voice_id, voice_name) to use for the given provider.

    Looks at the twin's per-provider column first. Falls back to the
    default voice for that provider if the column is NULL. Falls back
    to the twin's current_voice_id (legacy) if even that's missing.

    Args:
        twin: a Twin ORM instance (any attribute access works)
        provider: 'kokoro', 'minimax' or 'auto'

    Returns:
        (voice_id, voice_name) tuple
    """
    # 'auto' tries MiniMax FIRST, so the MiniMax voice is the one that
    # actually gets used. Resolve it explicitly instead of falling through
    # to the legacy column — and instead of handing a MiniMax voice id to
    # Kokoro on the fallback path (Kokoro would raise "Unknown Kokoro voice").
    if provider == "auto":
        provider = "minimax"

    # 'piper' is the legacy name for the local engine.
    if provider == "piper":
        provider = "kokoro"

    # 1. Try per-provider column
    if provider == "kokoro":
        voice_id = getattr(twin, "local_voice_id", None)
        voice_name = getattr(twin, "local_voice_name", None)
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
    return getattr(twin, "current_voice_id", DEFAULT_VOICES["kokoro"][0]), \
           getattr(twin, "current_voice_name", DEFAULT_VOICES["kokoro"][1])


def resolve_fallback_voice_for_provider(twin, provider: str) -> str | None:
    """Return the voice to use when the ACTIVE provider fails.

    In 'auto' mode the active provider is MiniMax and the fallback is
    the local engine, so the fallback voice must be a LOCAL voice id —
    not the MiniMax one that was just tried.
    """
    if provider != "auto":
        return None
    voice_id, _ = resolve_voice_for_provider(twin, "kokoro")
    return voice_id


def is_local_voice(voice_id: str) -> bool:
    """True if the id belongs to the local (Kokoro) voice catalogue."""
    from app.services.kokoro_tts import DEFAULT_VOICES as KOKORO_VOICES

    return voice_id in {v["id"] for v in KOKORO_VOICES}


def apply_voice_to_twin(twin, voice_id: str, voice_name: str) -> None:
    """Persist a voice choice onto the twin's per-provider columns.

    A voice id belongs to exactly ONE provider's catalogue. Writing a
    MiniMax id ("English_Upbeat_Woman") into the local column makes Kokoro
    raise "Unknown Kokoro voice" the moment it is the provider that actually
    runs — and vice versa. So the id is filed under the provider that
    owns it, and the other provider keeps its own last-known-good voice.
    """
    if is_local_voice(voice_id):
        twin.local_voice_id = voice_id
        twin.local_voice_name = voice_name
    else:
        twin.minimax_voice_id = voice_id
        twin.minimax_voice_name = voice_name

    # Legacy column — kept in sync for anything still reading it.
    twin.current_voice_id = voice_id
    twin.current_voice_name = voice_name


def apply_persona_voices(
    twin,
    minimax_voice_id: str | None = None,
    local_voice_id: str | None = None,
) -> None:
    """Apply a persona's voice to BOTH provider columns.

    A persona's gender has to survive a provider fallback. With
    TTS_PROVIDER=auto the MiniMax voice is primary, but when MiniMax is
    unavailable the local voice is what actually speaks — so a persona that
    only sets the MiniMax column would quietly change gender the moment
    the cloud provider fails.

    Each id is filed under the provider that owns it, so a MiniMax id never
    lands in the local column (Kokoro would raise "Unknown Kokoro voice").

    The legacy current_voice_id is set to the MiniMax voice, which is the
    primary provider in auto mode.
    """
    if minimax_voice_id and not is_local_voice(minimax_voice_id):
        twin.minimax_voice_id = minimax_voice_id
        twin.minimax_voice_name = minimax_voice_id
        twin.current_voice_id = minimax_voice_id
        twin.current_voice_name = minimax_voice_id

    if local_voice_id and is_local_voice(local_voice_id):
        twin.local_voice_id = local_voice_id
        twin.local_voice_name = local_voice_id
        if not minimax_voice_id:
            twin.current_voice_id = local_voice_id
            twin.current_voice_name = local_voice_id
