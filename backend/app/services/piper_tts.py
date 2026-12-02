"""Local Piper TTS backend.

Piper is an open-source, fast neural TTS system that runs entirely on your
machine. Quality is lower than MiniMax (more robotic, occasional mispronunciations)
but it's free, offline, and adds no cloud dependency.

Used when tts_provider is "piper" or "auto" (with MiniMax as the primary).

Voice files (.onnx + .onnx.json) are downloaded from
https://huggingface.co/rhasspy/piper-voices on first use and cached in
~/.cache/piper/. See https://rhasspy.github.io/piper-samples/ for samples.

Public API matches MiniMax TTSService:
  list_voices() -> list[dict]
  synthesize(text, voice_id, ...) -> bytes  # WAV audio (not MP3 like MiniMax)
  synthesize_cached(text, voice_id, cache_key) -> bytes
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


# HuggingFace repo with all Piper voice models
PIPER_VOICES_REPO = "rhasspy/piper-voices"
HF_VOICE_BASE = f"https://huggingface.co/{PIPER_VOICES_REPO}/resolve/main"


# A small set of well-known, high-quality English voices.
# These IDs match the directory layout on HuggingFace:
#   {lang}/{locale}/{name}/{quality}/{name}-{quality}.onnx[.json]
# The full list is at https://rhasspy.github.io/piper-samples/
DEFAULT_VOICES = [
    {
        "id": "en_US-amy-medium",
        "name": "Amy (US, female, friendly)",
        "gender": "female",
        "lang": "en",
        "locale": "US",
        "quality": "medium",
        "hf_path": "en/en_US/amy/medium",
    },
    {
        "id": "en_US-joe-medium",
        "name": "Joe (US, male, casual)",
        "gender": "male",
        "lang": "en",
        "locale": "US",
        "quality": "medium",
        "hf_path": "en/en_US/joe/medium",
    },
    {
        "id": "en_US-ryan-high",
        "name": "Ryan (US, male, expressive)",
        "gender": "male",
        "lang": "en",
        "locale": "US",
        "quality": "high",
        "hf_path": "en/en_US/ryan/high",
    },
    {
        "id": "en_US-lessac-medium",
        "name": "Lessac (US, female, professional)",
        "gender": "female",
        "lang": "en",
        "locale": "US",
        "quality": "medium",
        "hf_path": "en/en_US/lessac/medium",
    },
    {
        "id": "en_US-bryce-medium",
        "name": "Bryce (US, male, young)",
        "gender": "male",
        "lang": "en",
        "locale": "US",
        "quality": "medium",
        "hf_path": "en/en_US/bryce/medium",
    },
    {
        "id": "en_US-kusal-medium",
        "name": "Kusal (US, male, calm)",
        "gender": "male",
        "lang": "en",
        "locale": "US",
        "quality": "medium",
        "hf_path": "en/en_US/kusal/medium",
    },
    {
        "id": "en_GB-alan-medium",
        "name": "Alan (UK, male)",
        "gender": "male",
        "lang": "en",
        "locale": "GB",
        "quality": "medium",
        "hf_path": "en/en_GB/alan/medium",
    },
    {
        "id": "en_GB-jenny_dioco-medium",
        "name": "Jenny (UK, female)",
        "gender": "female",
        "lang": "en",
        "locale": "GB",
        "quality": "medium",
        "hf_path": "en/en_GB/jenny_dioco/medium",
    },
    {
        "id": "en_US-hfc_male-medium",
        "name": "Homebrew Classic (US, male)",
        "gender": "male",
        "lang": "en",
        "locale": "US",
        "quality": "medium",
        "hf_path": "en/en_US/hfc_male/medium",
    },
    {
        "id": "en_US-norman-medium",
        "name": "Norman (US, male, measured)",
        "gender": "male",
        "lang": "en",
        "locale": "US",
        "quality": "medium",
        "hf_path": "en/en_US/norman/medium",
    },
    {
        "id": "en_US-arctic-medium",
        "name": "Arctic (US, male, gruff)",
        "gender": "male",
        "lang": "en",
        "locale": "US",
        "quality": "medium",
        "hf_path": "en/en_US/arctic/medium",
    },
    {
        "id": "en_GB-northern_english_male-medium",
        "name": "Northern English (GB, male)",
        "gender": "male",
        "lang": "en",
        "locale": "GB",
        "quality": "medium",
        "hf_path": "en/en_GB/northern_english_male/medium",
    },
]


class PiperTTS:
    """Local Piper TTS wrapper.

    Downloads voice models on first use (one-time cost), then runs entirely
    offline. Synthesis is CPU-friendly but faster on GPU.
    """

    def __init__(self):
        s = get_settings()
        self.cache_dir = s.piper_model_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.length_scale = s.piper_length_scale
        self.noise_scale = s.piper_noise_scale
        self.noise_w_scale = s.piper_noise_w_scale
        self._piper = None  # Lazy import (piper is a heavy native dep)

    def _ensure_piper(self):
        """Lazy import piper. Raises ImportError if not installed."""
        if self._piper is None:
            try:
                # piper-tts Python bindings; uses onnxruntime under the hood
                from piper import PiperVoice  # type: ignore
                self._piper = PiperVoice
            except ImportError as e:
                raise ImportError(
                    "piper-tts is not installed. Add 'piper-tts' to requirements.txt "
                    "and rebuild the backend image, or set TTS_PROVIDER=minimax."
                ) from e
        return self._piper

    def _voice_path(self, voice_meta: dict) -> Path:
        """Get the local path where a voice's .onnx file should live."""
        return self.cache_dir / f"{voice_meta['id']}.onnx"

    def _voice_config_path(self, voice_meta: dict) -> Path:
        return self.cache_dir / f"{voice_meta['id']}.onnx.json"

    def _download_voice(self, voice_meta: dict) -> tuple[Path, Path]:
        """Download a voice from HuggingFace if not already cached.

        Returns (onnx_path, config_path).
        """
        onnx_path = self._voice_path(voice_meta)
        config_path = self._voice_config_path(voice_meta)

        if onnx_path.exists() and config_path.exists():
            return onnx_path, config_path

        hf_path = voice_meta["hf_path"]
        onnx_url = f"{HF_VOICE_BASE}/{hf_path}/{voice_meta['id']}.onnx"
        config_url = f"{HF_VOICE_BASE}/{hf_path}/{voice_meta['id']}.onnx.json"

        logger.info("piper_downloading_voice", voice_id=voice_meta["id"])

        for url, dest in [(onnx_url, onnx_path), (config_url, config_path)]:
            if dest.exists():
                continue
            logger.info("piper_downloading_file", url=url, dest=str(dest))
            urllib.request.urlretrieve(url, dest)

        return onnx_path, config_path

    def _get_voice(self, voice_id: str):
        """Load or download a Piper voice. Returns the PiperVoice object."""
        voice_meta = next(
            (v for v in DEFAULT_VOICES if v["id"] == voice_id), None
        )
        if voice_meta is None:
            raise ValueError(
                f"Unknown Piper voice: {voice_id}. "
                f"Available: {[v['id'] for v in DEFAULT_VOICES]}"
            )

        onnx_path, config_path = self._download_voice(voice_meta)
        PiperVoice = self._ensure_piper()
        return PiperVoice.load(str(onnx_path), config_path=str(config_path))

    async def synthesize(self, text: str, voice_id: str, **_kwargs: Any) -> bytes:
        """Synthesize text to WAV audio bytes.

        Returns WAV (not MP3 like MiniMax). Telegram accepts WAV for sendVoice.
        """
        loop = asyncio.get_event_loop()
        # piper synthesis is sync, run in executor
        return await loop.run_in_executor(
            None, self._synthesize_sync, text, voice_id
        )

    def _synthesize_sync(self, text: str, voice_id: str) -> bytes:
        voice = self._get_voice(voice_id)
        import io
        import wave
        # Piper's synthesize_wav expects a wave.Wave_write object (file-like).
        # Use BytesIO + wave.open to write to memory and read back as bytes.
        wav_buf = io.BytesIO()
        with wave.open(wav_buf, "wb") as wav_file:
            voice.synthesize_wav(text, wav_file)
        return wav_buf.getvalue()

    async def synthesize_cached(
        self, text: str, voice_id: str, cache_key: str
    ) -> bytes:
        """Synthesize with disk caching keyed on (text, voice_id)."""
        cache_path = self.cache_dir / voice_id / f"{cache_key}.wav"
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        if cache_path.exists():
            return cache_path.read_bytes()

        audio = await self.synthesize(text, voice_id)
        cache_path.write_bytes(audio)
        return audio

    def list_voices(self) -> list[dict]:
        """Return the curated list of available voices."""
        # Convert Piper format to match MiniMax format for UI compatibility
        return [
            {
                "id": v["id"],
                "name": v["name"],
                "gender": v["gender"],
                "provider": "piper",
            }
            for v in DEFAULT_VOICES
        ]


# Singleton
_piper: PiperTTS | None = None


def get_piper_tts() -> PiperTTS:
    global _piper
    if _piper is None:
        _piper = PiperTTS()
    return _piper
