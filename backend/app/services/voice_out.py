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
from app.services.minimax_voice_catalogue import (
    MINIMAX_SYSTEM_VOICES,
    MINIMAX_VOICE_DESCRIPTIONS,
    MINIMAX_VOICE_GENDER,
)

logger = structlog.get_logger(__name__)


# MiniMax T2A v2 endpoint (overseas/global)
# For Mainland China use https://api.minimaxi.chat/v1/t2a_v2
MINIMAX_T2A_URL = "https://api.minimax.io/v1/t2a_v2"

# Get Voice endpoint. Returns every system voice with its id, name AND a
# natural-language description. It does NOT consume credit, so it works
# even on an account with no balance -- which makes it the only MiniMax
# call that stays useful while the account is out of credit.
MINIMAX_GET_VOICE_URL = "https://api.minimax.io/v1/get_voice"

# Live catalogue, refreshed from the API at startup. The bundled
# module is the fallback when the API is unreachable.
_live_catalogue: dict[str, dict[str, str]] = {}


async def refresh_voice_catalogue() -> int:
    """Refresh the live voice catalogue from MiniMax. Returns the count.

    Safe to call on an account with no balance: the Get Voice endpoint is
    not billed. A failure is not fatal -- the bundled catalogue is used
    instead, so this can never leave the app without a voice list.
    """
    global _live_catalogue

    settings = get_settings()
    if not settings.minimax_api_key:
        return 0

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(
                MINIMAX_GET_VOICE_URL,
                headers={
                    "Authorization": f"Bearer {settings.minimax_api_key}",
                    "Content-Type": "application/json",
                },
                json={"voice_type": "all"},
            )
        payload = r.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("minimax_voice_catalogue_refresh_failed", error=str(exc))
        return 0

    base = payload.get("base_resp") or {}
    if base.get("status_code") != 0:
        logger.warning(
            "minimax_voice_catalogue_refresh_failed",
            status_code=base.get("status_code"),
            status_msg=base.get("status_msg"),
        )
        return 0

    voices = payload.get("system_voice") or []
    if not voices:
        return 0

    catalogue: dict[str, dict[str, str]] = {}
    for v in voices:
        vid = v.get("voice_id")
        if not vid:
            continue
        catalogue[vid] = {
            "name": v.get("voice_name") or vid,
            "description": " ".join(v.get("description") or []).strip(),
        }
    _live_catalogue = catalogue
    logger.info("minimax_voice_catalogue_refreshed", count=len(catalogue))
    return len(catalogue)


def _catalogue() -> dict[str, dict[str, str]]:
    """The live catalogue if we have one, else the bundled snapshot."""
    if _live_catalogue:
        return _live_catalogue
    return {
        vid: {"name": name, "description": MINIMAX_VOICE_DESCRIPTIONS.get(vid, "")}
        for vid, name in MINIMAX_SYSTEM_VOICES.items()
    }


@dataclass
class VoiceMetadata:
    """Cached metadata about a voice (gender, F0, etc)."""

    voice_id: str
    name: str
    gender: str  # 'male' | 'female'
    target_f0_hz: float
    measured_f0_hz: float | None = None
    stability_score: float | None = None  # 0-1, how consistent renders are


# MiniMax error codes that mean "this account/key cannot pay for API calls
# right now", as opposed to a transient failure or a malformed request.
#
#   1008 insufficient balance    -> the account has no API credit
#   2053 insufficient credit     -> credit exhausted
#   2067 usage limit reached and credit auto consumption is off
#   2057 not token plan token    -> this endpoint needs an M Plan key
#
# All of them are resolved by the operator adding credit (or using the
# right key type), and none of them get better by being retried on every
# single message -- so the app trips a circuit breaker instead.
BALANCE_ERROR_CODES = frozenset({1008, 2053, 2057, 2067})


class MiniMaxAccountError(RuntimeError):
    """The MiniMax account/key cannot pay for API calls right now.

    Distinct from a generic API failure so callers can tell "the account is
    out of credit" (do not retry, tell the operator) apart from "the request
    failed" (retry is reasonable).
    """

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(f"MiniMax account error {status_code}: {message}")
        self.status_code = status_code
        self.message = message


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
        self.text_normalization_mode = s.minimax_text_normalization_mode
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
        """Return the available MiniMax voices.

        Two sources are merged:

        1. settings.curated_voices -- a small, audited set that carries
           measured F0 targets. F0 drives which of several generated takes
           gets picked, so the measured values matter.
        2. The full system catalogue (live when reachable, bundled
           otherwise). These carry no measured F0, so the take selection
           infers the target from the voice's own first take.

        Every entry has id/name/gender/f0 because the UI's voice picker
        requires all four. For catalogue-only voices the F0 is the gender
        default, used for display and take selection.
        """
        settings = get_settings()
        male_f0 = settings.minimax_f0_target_hz_male
        female_f0 = settings.minimax_f0_target_hz_female

        voices: dict[str, dict] = {}

        # Catalogue first, so the audited entries below can override them.
        # English only: every persona and every prompt in this app is
        # English, and the full multilingual catalogue is still available
        # through fetch_full_voice_list() (the /voices command).
        for vid, meta in _catalogue().items():
            if not vid.startswith("English_"):
                continue
            gender = MINIMAX_VOICE_GENDER.get(vid)
            if gender is None:
                continue
            voices[vid] = {
                "id": vid,
                "name": meta["name"],
                "gender": gender,
                "f0": male_f0 if gender == "male" else female_f0,
                "description": meta.get("description", ""),
            }

        # Audited entries win: their F0 is measured, not a default.
        for vid, meta in self.curated_voices.items():
            gender = meta.get("gender") or MINIMAX_VOICE_GENDER.get(vid)
            if gender is None:
                continue
            voices[vid] = {
                "id": vid,
                "name": meta.get("name") or vid,
                "gender": gender,
                "f0": meta.get("f0") or (male_f0 if gender == "male" else female_f0),
                "description": MINIMAX_VOICE_DESCRIPTIONS.get(vid, ""),
            }

        return sorted(voices.values(), key=lambda v: (v["gender"], v["name"]))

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
            # "quality" runs a hybrid LLM + rule-based normalizer, which
            # noticeably improves how numbers and abbreviations are read.
            # Non-streaming requests on speech-2.6/2.8 honour it; older
            # models silently fall back to "basic".
            "text_normalization_mode": self.text_normalization_mode,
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
            if base_status in BALANCE_ERROR_CODES:
                raise MiniMaxAccountError(base_status, msg)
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
            target = v.get("f0")
        else:
            target = None
        if target is None:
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

        MiniMax DOES expose the list -- POST /v1/get_voice -- and the app
        refreshes it at startup. That endpoint is not billed, so it works
        even on an account with no balance. The bundled catalogue is the
        fallback when the API cannot be reached.
        """
        catalogue = _catalogue()
        return [
            {
                "voice_id": vid,
                "voice_name": meta["name"],
                "description": meta.get("description", ""),
                "gender": MINIMAX_VOICE_GENDER.get(vid),
            }
            for vid, meta in sorted(catalogue.items())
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
        account_errors: list[MiniMaxAccountError] = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                if isinstance(result, MiniMaxAccountError):
                    account_errors.append(result)
                logger.warning("tts_take_failed", take=i, error=str(result))
                continue
            audio = result
            f0 = await asyncio.get_event_loop().run_in_executor(
                None, self.measure_f0, audio
            )
            candidates.append((f0, audio))

        if not candidates:
            # If every take failed because the account cannot pay, raise THAT
            # -- it is not a generic failure and the caller needs to know it
            # is an account problem, not a flaky request.
            if account_errors:
                raise account_errors[0]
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
