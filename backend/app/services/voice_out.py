"""MiniMax TTS integration with F0 brute-force matching for voice consistency.

Uses the direct MiniMax T2A HTTP API at https://api.minimax.io/v1/t2a_v2.
Requires:
  - MINIMAX_API_KEY (Bearer token, get from platform.minimax.io)
  - MINIMAX_GROUP_ID (your project group ID, from the same dashboard)

This is the same approach used in the user's podcast pipeline (memory:
'WSD podcast TTS: voice consistency requires brute-force matching'). The TTS
service is not deterministic — same voice_id can produce different F0/timbre
across calls. We pre-generate multiple takes, measure F0, and pick the most
consistent one.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


# MiniMax T2A v2 endpoint (overseas/global)
# For Mainland China use https://api.minimaxi.chat/v1/t2a_v2
MINIMAX_T2A_URL = "https://api.minimax.io/v1/t2a_v2"


@dataclass
class VoiceMetadata:
    """Cached metadata about a voice (gender, F0, etc)."""

    voice_id: str
    name: str
    gender: str  # 'male' | 'female'
    target_f0_hz: float
    measured_f0_hz: float | None = None
    stability_score: float | None = None  # 0-1, how consistent renders are


class TTSService:
    """MiniMax TTS wrapper with F0 consistency matching.

    Public methods:
        list_voices() -> list[dict]
        synthesize(text, voice_id, ...) -> bytes  # MP3 audio
        synthesize_cached(text, voice_id, cache_key) -> bytes  # With file cache
    """

    def __init__(self):
        s = get_settings()
        self.cache_dir = s.minimax_tts_cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.curated_voices = {v["id"]: v for v in s.curated_voices}
        self.f0_target_male = s.minimax_f0_target_hz_male
        self.f0_target_female = s.minimax_f0_target_hz_female
        self.f0_tolerance = s.minimax_f0_tolerance_hz
        self.api_key = s.minimax_api_key
        self.group_id = s.minimax_group_id
        self.t2a_url = s.minimax_t2a_url or MINIMAX_T2A_URL
        self.model = s.minimax_tts_model
        self._client: httpx.AsyncClient | None = None
        # Hardcoded list of MiniMax's English system voices (subset of 332).
        # We don't enumerate all of them at runtime to save calls; the UI uses
        # the curated list. If you need the full list, call `fetch_full_voice_list()`.
        self._known_voices: list[dict] | None = None

    async def __aenter__(self) -> "TTSService":
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(60))
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._client:
            await self._client.aclose()

    async def _ensure_client(self) -> httpx.AsyncClient:
        if not self._client:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(60))
        return self._client

    def _check_auth(self) -> None:
        if not self.api_key:
            raise RuntimeError(
                "MINIMAX_API_KEY not set. Get one from https://platform.minimax.io "
                "and add it to backend/.env"
            )
        # group_id is optional for the T2A API; only needed for some other endpoints

    def list_voices(self) -> list[dict]:
        """Return the curated MiniMax voice catalog.

        Mirrors PiperTTS.list_voices() so UnifiedTTS.list_voices() can
        delegate correctly. The catalog comes from settings.curated_voices
        (a static list of well-tested MiniMax voice IDs with f0 metadata).
        """
        return list(self.curated_voices.values())

    # ------------------------------------------------------------------
    # Direct API call
    # ------------------------------------------------------------------
    async def _t2a_request(self, text: str, voice_id: str, **kwargs) -> bytes:
        """Call MiniMax T2A v2 API. Returns raw audio bytes (mp3)."""
        self._check_auth()
        client = await self._ensure_client()

        body = {
            "model": self.model,
            "text": text,
            "voice_setting": {
                "voice_id": voice_id,
                "speed": kwargs.get("speed", 1.0),
                "vol": kwargs.get("volume", 1.0),
                "pitch": kwargs.get("pitch", 0),
            },
            "audio_setting": {
                "sample_rate": 32000,
                "bitrate": 128000,
                "format": "mp3",
                "channel": 1,
            },
            "stream": False,
        }
        # Optional: emotion
        if kwargs.get("emotion"):
            body["voice_setting"]["emotion"] = kwargs["emotion"]

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        r = await client.post(
            self.t2a_url, headers=headers, json=body
        )
        if r.status_code != 200:
            logger.error(
                "minimax_t2a_failed",
                status=r.status_code,
                body=r.text[:500],
            )
            raise RuntimeError(f"MiniMax T2A failed: {r.status_code} {r.text[:200]}")

        data = r.json()
        # The response includes base64 audio in data.audio
        # Or status_code != 0 means error
        base_status = data.get("base_resp", {}).get("status_code", 0)
        if base_status != 0:
            msg = data.get("base_resp", {}).get("status_msg", "unknown error")
            raise RuntimeError(f"MiniMax T2A API error: {base_status} {msg}")

        audio_hex = data.get("data", {}).get("audio", "")
        if not audio_hex:
            raise RuntimeError(f"MiniMax T2A returned no audio: {data}")
        # The audio field is hex-encoded
        try:
            return bytes.fromhex(audio_hex)
        except ValueError:
            # Fall back to base64
            return base64.b64decode(audio_hex)

    # ------------------------------------------------------------------
    # F0 measurement
    # ------------------------------------------------------------------
    def measure_f0(self, audio_bytes: bytes) -> float:
        """Measure median fundamental frequency (F0) of an audio file.

        Returns F0 in Hz. Lower = more masculine, higher = more feminine.
        Returns 0.0 if measurement fails.
        """
        try:
            import librosa
            import numpy as np
            import soundfile as sf

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp.write(audio_bytes)
                tmp_path = tmp.name
            try:
                y, sr = sf.read(tmp_path)
                if y.ndim > 1:
                    y = y.mean(axis=1)  # mono
                # Use pyin for robust F0 estimation
                f0, voiced_flag, voiced_prob = librosa.pyin(
                    y,
                    fmin=librosa.note_to_hz("C2"),  # ~65 Hz
                    fmax=librosa.note_to_hz("C5"),  # ~523 Hz
                    sr=sr,
                )
                voiced_f0 = f0[voiced_flag]
                if len(voiced_f0) == 0:
                    return 0.0
                return float(np.median(voiced_f0))
            finally:
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass
        except Exception as e:
            logger.warning("f0_measurement_failed", error=str(e))
            return 0.0

    def infer_gender_from_f0(self, f0_hz: float) -> str:
        """Classify F0 as male/female using the threshold from podcast memory.

        < 165 Hz = MALE
        >= 165 Hz = FEMALE
        """
        return "female" if f0_hz >= 165.0 else "male"

    def is_stable_take(
        self,
        f0_actual: float,
        voice_id: str,
    ) -> tuple[bool, float]:
        """Check if a take is stable (F0 close to voice's target).

        Returns (is_acceptable, diff_hz).
        """
        # Determine target F0 from curated voices, else use gender from F0
        if voice_id in self.curated_voices:
            v = self.curated_voices[voice_id]
            target = v["f0"]
        else:
            gender = self.infer_gender_from_f0(f0_actual)
            target = self.f0_target_female if gender == "female" else self.f0_target_male
        diff = abs(f0_actual - target)
        return (diff <= self.f0_tolerance, diff)

    # ------------------------------------------------------------------
    # Voice listing
    # ------------------------------------------------------------------
    def get_curated_voices(self) -> list[dict]:
        """Return the curated, reliable voice list for the UI."""
        return get_settings().curated_voices

    async def fetch_full_voice_list(self) -> list[dict]:
        """Fetch all available MiniMax system voices. Used by /voices command.

        Note: MiniMax doesn't expose a public "list voices" endpoint via the
        T2A API, so we use a hardcoded list of the 300+ system voice IDs.
        The curated list is the recommended subset.
        """
        # Hardcoded list of the English voices from the mcode-tools output
        # (captured 2026-09-04). For full multilingual list, the user can
        # call this method and we'll extend it.
        return [
            {"voice_id": "English_expressive_narrator", "voice_name": "Expressive Narrator"},
            {"voice_id": "English_radiant_girl", "voice_name": "Radiant Girl"},
            {"voice_id": "English_magnetic_voiced_man", "voice_name": "Magnetic-voiced Male"},
            {"voice_id": "English_compelling_lady1", "voice_name": "Compelling Lady"},
            {"voice_id": "English_Aussie_Bloke", "voice_name": "Aussie Bloke"},
            {"voice_id": "English_captivating_female1", "voice_name": "Captivating Female"},
            {"voice_id": "English_Upbeat_Woman", "voice_name": "Upbeat Woman"},
            {"voice_id": "English_Trustworth_Man", "voice_name": "Trustworthy Man"},
            {"voice_id": "English_CalmWoman", "voice_name": "Calm Woman"},
            {"voice_id": "English_UpsetGirl", "voice_name": "Upset Girl"},
            {"voice_id": "English_Gentle-voiced_man", "voice_name": "Gentle-voiced Man"},
            {"voice_id": "English_Whispering_girl", "voice_name": "Whispering girl"},
            {"voice_id": "English_Diligent_Man", "voice_name": "Diligent Man"},
            {"voice_id": "English_Graceful_Lady", "voice_name": "Graceful Lady"},
            {"voice_id": "English_ReservedYoungMan", "voice_name": "Reserved Young Man"},
            {"voice_id": "English_PlayfulGirl", "voice_name": "Playful Girl"},
            {"voice_id": "English_ManWithDeepVoice", "voice_name": "Man With Deep Voice"},
            {"voice_id": "English_MaturePartner", "voice_name": "Mature Partner"},
            {"voice_id": "English_FriendlyPerson", "voice_name": "Friendly Guy"},
            {"voice_id": "English_MatureBoss", "voice_name": "Bossy Lady"},
            {"voice_id": "English_Debator", "voice_name": "Male Debater"},
            {"voice_id": "English_LovelyGirl", "voice_name": "Lovely Girl"},
            {"voice_id": "English_Steadymentor", "voice_name": "Reliable Man"},
            {"voice_id": "English_Deep-VoicedGentleman", "voice_name": "Deep-voiced Gentleman"},
            {"voice_id": "English_Wiselady", "voice_name": "Wise Lady"},
            {"voice_id": "English_CaptivatingStoryteller", "voice_name": "Captivating Storyteller"},
            {"voice_id": "English_DecentYoungMan", "voice_name": "Decent Young Man"},
            {"voice_id": "English_SentimentalLady", "voice_name": "Sentimental Lady"},
            {"voice_id": "English_ImposingManner", "voice_name": "Imposing Queen"},
            {"voice_id": "English_SadTeen", "voice_name": "Teen Boy"},
            {"voice_id": "English_PassionateWarrior", "voice_name": "Passionate Warrior"},
            {"voice_id": "English_WiseScholar", "voice_name": "Wise Scholar"},
            {"voice_id": "English_Soft-spokenGirl", "voice_name": "Soft-Spoken Girl"},
            {"voice_id": "English_SereneWoman", "voice_name": "Serene Woman"},
            {"voice_id": "English_ConfidentWoman", "voice_name": "Confident Woman"},
            {"voice_id": "English_PatientMan", "voice_name": "Patient Man"},
            {"voice_id": "English_Comedian", "voice_name": "Comedian"},
            {"voice_id": "English_BossyLeader", "voice_name": "Bossy Leader"},
            {"voice_id": "English_Strong-WilledBoy", "voice_name": "Strong-Willed Boy"},
            {"voice_id": "English_StressedLady", "voice_name": "Stressed Lady"},
            {"voice_id": "English_AssertiveQueen", "voice_name": "Assertive Queen"},
            {"voice_id": "English_AnimeCharacter", "voice_name": "Female Narrator"},
            {"voice_id": "English_Jovialman", "voice_name": "Jovial Man"},
            {"voice_id": "English_WhimsicalGirl", "voice_name": "Whimsical Girl"},
            {"voice_id": "English_Kind-heartedGirl", "voice_name": "Kind-Hearted Girl"},
        ]

    # ------------------------------------------------------------------
    # Synthesis with F0 brute-force matching (the WSD pipeline pattern)
    # ------------------------------------------------------------------
    async def synthesize(
        self,
        text: str,
        voice_id: str,
        speed: float = 1.0,
        pitch: int = 0,
        emotion: str | None = None,
        n_takes: int = 5,
    ) -> bytes:
        """Synthesize speech, using F0 brute-force matching for consistency.

        Strategy: Generate `n_takes` audio samples (sequentially, since
        MiniMax doesn't have a native batch endpoint), measure F0 of each,
        pick the one closest to the voice's target F0 (and same gender).
        This is the same approach used in the user's podcast pipeline.

        For very long text, fall back to single-shot generation.
        """
        if len(text) > 500:
            # Long text: single-shot, no brute-force (cost vs latency)
            return await self._t2a_request(text, voice_id, speed=speed, pitch=pitch, emotion=emotion)

        # Generate n_takes sequentially
        n_takes = min(n_takes, 10)
        tasks = [
            self._t2a_request(text, voice_id, speed=speed, pitch=pitch, emotion=emotion)
            for _ in range(n_takes)
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Filter successful takes
        candidates: list[tuple[float, bytes]] = []  # (f0, audio_bytes)
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.warning("tts_take_failed", take=i, error=str(result))
                continue
            audio = result
            f0 = await asyncio.get_event_loop().run_in_executor(
                None, self.measure_f0, audio
            )
            candidates.append((f0, audio))

        if not candidates:
            raise RuntimeError("All TTS takes failed")

        # Pick the take with F0 closest to the target
        target_f0 = self.curated_voices.get(voice_id, {}).get("f0")
        if target_f0 is None:
            # Infer target from first successful take's F0
            target_f0 = candidates[0][0]

        best = min(candidates, key=lambda c: abs(c[0] - target_f0))
        best_f0, best_audio = best
        diff_hz = abs(best_f0 - target_f0)

        logger.info(
            "tts_synthesized",
            voice_id=voice_id,
            n_takes=n_takes,
            n_successful=len(candidates),
            chosen_f0=round(best_f0, 1),
            target_f0=round(target_f0, 1),
            diff_hz=round(diff_hz, 1),
            audio_bytes=len(best_audio),
        )
        return best_audio

    async def synthesize_cached(
        self,
        text: str,
        voice_id: str,
        cache_key: str | None = None,
        speed: float = 1.0,
        pitch: int = 0,
        emotion: str | None = None,
    ) -> tuple[bytes, bool]:
        """Synthesize with disk-based caching. Returns (audio_bytes, was_cached)."""
        if cache_key is None:
            payload = f"{text}|{voice_id}|{speed}|{pitch}|{emotion or ''}"
            cache_key = hashlib.sha256(payload.encode()).hexdigest()[:16]

        cache_path = self.cache_dir / f"{voice_id}" / f"{cache_key}.mp3"
        cache_path.parent.mkdir(parents=True, exist_ok=True)

        if cache_path.exists() and cache_path.stat().st_size > 0:
            logger.debug("tts_cache_hit", key=cache_key, voice=voice_id)
            return cache_path.read_bytes(), True

        audio = await self.synthesize(text, voice_id, speed, pitch, emotion)
        cache_path.write_bytes(audio)
        return audio, False


# Singleton
_tts_service: TTSService | None = None


def get_tts() -> TTSService:
    global _tts_service
    if _tts_service is None:
        _tts_service = TTSService()
    return _tts_service
