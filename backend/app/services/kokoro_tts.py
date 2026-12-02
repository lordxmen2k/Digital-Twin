"""Local Kokoro TTS backend.

Kokoro-82M (Apache 2.0) running on ONNX Runtime. This replaced Piper:
Piper read as flat and robotic, and the complaint about the voice was
that it "lacks emotion and relatability, sounds too uniform".

Two things make Kokoro better than Piper here:

  1. The model itself. It was trained on far more, and better, data than
     the Piper voices, and it intonates from the punctuation in the text.

  2. The expression layer below. Kokoro renders a whole paragraph as one
     continuous contour, which -- over a long reply -- still reads as
     uniform. This renders sentence by sentence and gives each sentence
     its own pace, loudness and closing cadence, so the delivery moves
     instead of holding one note for the whole message.

Model files (~325 MB + 28 MB) are downloaded once from the upstream
GitHub release and cached under .cache/kokoro/.

Public API matches the other TTS backends:
  list_voices() -> list[dict]
  synthesize(text, voice_id, ...) -> bytes  # WAV audio
  synthesize_cached(text, voice_id, cache_key) -> bytes
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import re
import urllib.request
import wave
from pathlib import Path
from typing import Any

import numpy as np
import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


KOKORO_MODEL_FILE = "kokoro-v1.0.onnx"
KOKORO_VOICES_FILE = "voices-v1.0.bin"

# Curated English voices. "grade" is the upstream VOICES.md estimate of how
# much (and how good) training data a voice had -- it is the single best
# predictor of how a voice sounds, so it is what the voice picker sorts on.
#
# Naming: <accent><gender>_<name> -- 'a' American, 'b' British, 'f' female,
# 'm' male. See https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md
DEFAULT_VOICES: list[dict[str, Any]] = [
    # ── American female ────────────────────────────────────────────────────
    {"id": "af_heart", "name": "Heart (US, female, warm)", "gender": "female",
     "lang": "en-us", "grade": "A"},
    {"id": "af_bella", "name": "Bella (US, female, bright)", "gender": "female",
     "lang": "en-us", "grade": "A-"},
    {"id": "af_nicole", "name": "Nicole (US, female, husky)", "gender": "female",
     "lang": "en-us", "grade": "B-"},
    {"id": "af_sarah", "name": "Sarah (US, female, even)", "gender": "female",
     "lang": "en-us", "grade": "C+"},
    {"id": "af_aoede", "name": "Aoede (US, female, clear)", "gender": "female",
     "lang": "en-us", "grade": "C+"},
    {"id": "af_kore", "name": "Kore (US, female, composed)", "gender": "female",
     "lang": "en-us", "grade": "C+"},
    {"id": "af_alloy", "name": "Alloy (US, female, neutral)", "gender": "female",
     "lang": "en-us", "grade": "C"},
    {"id": "af_jessica", "name": "Jessica (US, female, soft)", "gender": "female",
     "lang": "en-us", "grade": "D"},
    {"id": "af_nova", "name": "Nova (US, female, crisp)", "gender": "female",
     "lang": "en-us", "grade": "D"},
    {"id": "af_river", "name": "River (US, female, relaxed)", "gender": "female",
     "lang": "en-us", "grade": "D"},
    {"id": "af_sky", "name": "Sky (US, female, airy)", "gender": "female",
     "lang": "en-us", "grade": "C-"},
    # ── British female ─────────────────────────────────────────────────────
    {"id": "bf_emma", "name": "Emma (GB, female)", "gender": "female",
     "lang": "en-gb", "grade": "B-"},
    {"id": "bf_isabella", "name": "Isabella (GB, female)", "gender": "female",
     "lang": "en-gb", "grade": "C"},
    {"id": "bf_alice", "name": "Alice (GB, female)", "gender": "female",
     "lang": "en-gb", "grade": "D"},
    {"id": "bf_lily", "name": "Lily (GB, female)", "gender": "female",
     "lang": "en-gb", "grade": "D"},
    # ── American male ──────────────────────────────────────────────────────
    {"id": "am_puck", "name": "Puck (US, male, quick)", "gender": "male",
     "lang": "en-us", "grade": "C+"},
    {"id": "am_fenrir", "name": "Fenrir (US, male, deep)", "gender": "male",
     "lang": "en-us", "grade": "C+"},
    {"id": "am_michael", "name": "Michael (US, male, easy)", "gender": "male",
     "lang": "en-us", "grade": "C+"},
    {"id": "am_echo", "name": "Echo (US, male, smooth)", "gender": "male",
     "lang": "en-us", "grade": "D"},
    {"id": "am_eric", "name": "Eric (US, male, energetic)", "gender": "male",
     "lang": "en-us", "grade": "D"},
    {"id": "am_onyx", "name": "Onyx (US, male, low)", "gender": "male",
     "lang": "en-us", "grade": "D"},
    {"id": "am_adam", "name": "Adam (US, male)", "gender": "male",
     "lang": "en-us", "grade": "F+"},
    {"id": "am_santa", "name": "Santa (US, male, festive)", "gender": "male",
     "lang": "en-us", "grade": "D-"},
    # ── British male ───────────────────────────────────────────────────────
    {"id": "bm_george", "name": "George (GB, male, measured)", "gender": "male",
     "lang": "en-gb", "grade": "C"},
    {"id": "bm_fable", "name": "Fable (GB, male, rich)", "gender": "male",
     "lang": "en-gb", "grade": "C"},
    {"id": "bm_lewis", "name": "Lewis (GB, male, grave)", "gender": "male",
     "lang": "en-gb", "grade": "D+"},
    {"id": "bm_daniel", "name": "Daniel (GB, male, plain)", "gender": "male",
     "lang": "en-gb", "grade": "D"},
]

# Sentence boundary. Keeps the punctuation with the sentence it closes, and
# treats an ellipsis as a boundary too -- "..." is where a speaker trails off.
SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+")

# The punctuation that ends a sentence, as the phonemizer emits it.
SENTENCE_MARKS = ".!?…"


def split_sentences(text: str) -> list[str]:
    """Split text into sentences, keeping terminal punctuation attached."""
    parts = [p.strip() for p in SENTENCE_RE.split(text.strip()) if p.strip()]
    return parts or ([text.strip()] if text.strip() else [])


def sentence_wobble(seed: str, sentence: str, index: int) -> float:
    """A deterministic value in [-1, 1] for one sentence of one reply.

    Deterministic so the same reply always renders the same way: the
    synthesized audio is cached on disk, and a delivery that changed from
    one read to the next would sound like the bot changed its mind
    mid-sentence.
    """
    digest = hashlib.blake2b(
        f"{seed}\x00{sentence}\x00{index}".encode("utf-8"), digest_size=8
    ).digest()
    return (int.from_bytes(digest, "big") / 2**64) * 2.0 - 1.0


def lang_for_voice(voice_id: str) -> str:
    """The espeak voice code for a Kokoro voice.

    The accent letter leads the id: 'a' American, 'b' British.
    """
    return "en-gb" if voice_id.startswith("b") else "en-us"


def apply_gain(samples: np.ndarray, decibels: float) -> np.ndarray:
    """Scale a signal by a number of decibels."""
    if not decibels:
        return samples
    return (samples * (10.0 ** (decibels / 20.0))).astype(np.float32)


def shift_tail_pitch(
    samples: np.ndarray,
    sample_rate: int,
    semitones: float,
    tail_fraction: float = 0.45,
    fade_ms: float = 40.0,
) -> np.ndarray:
    """Shift the pitch of the closing part of a phrase.

    Shifting a whole phrase moves the speaker's baseline pitch, which
    reads as a different (usually larger) person rather than as
    expression. Shifting only the tail changes the cadence -- the fall
    or rise that closes the sentence -- while leaving the baseline where
    the voice normally sits.

    The two regions are crossfaded, because a phase vocoder leaves the
    shifted signal out of phase with the original and a hard join clicks.
    """
    if not semitones or len(samples) == 0:
        return samples

    import librosa

    tail_start = int(len(samples) * (1.0 - tail_fraction))
    if tail_start <= 0:
        return librosa.effects.pitch_shift(
            samples, sr=sample_rate, n_steps=semitones
        ).astype(np.float32)

    head = samples[:tail_start]
    tail = samples[tail_start:]
    shifted = librosa.effects.pitch_shift(
        tail, sr=sample_rate, n_steps=semitones
    ).astype(np.float32)
    if len(shifted) != len(tail):
        return samples

    fade = min(int(sample_rate * fade_ms / 1000.0), len(tail) // 2)
    if fade <= 0:
        return np.concatenate([head, shifted]).astype(np.float32)

    # Equal-power crossfade: the two signals sum to constant power, so the
    # join does not dip in level the way a linear fade would.
    ramp = np.linspace(0.0, np.pi / 2.0, fade, dtype=np.float32)
    cross = tail[:fade] * np.cos(ramp) + shifted[:fade] * np.sin(ramp)

    # head, then the crossfade, then the rest of the SHIFTED tail. The
    # shifted signal has to take over completely after the crossfade --
    # blending back to the unshifted tail would undo the shift.
    return np.concatenate([head, cross, shifted[fade:]]).astype(np.float32)


def sentence_boundaries(timings: list) -> list[float]:
    """The end time, in seconds, of every sentence in the rendered audio.

    The model's phoneme timings say when each sound is spoken, so the
    punctuation mark that closes a sentence marks where one sentence ends
    and the next begins.
    """
    return [
        float(t.end)
        for t in timings
        if getattr(t, "phoneme", "") in SENTENCE_MARKS
    ]


def apply_sentence_gains(
    samples: np.ndarray,
    sample_rate: int,
    boundaries: list[float],
    gains: list[float],
    ramp_ms: float = 140.0,
) -> np.ndarray:
    """Give each region of the audio its own loudness, ramped so the joins
    do not click.

    The boundaries split the audio into len(boundaries) + 1 regions, and
    there is one gain per region: the first region runs up to the first
    boundary, and the last region is whatever follows the final boundary.

    Loudness movement is the part of the delivery that can be varied
    without touching the pitch: a phase vocoder would distort the voice's
    timbre, but a gain envelope cannot. Humans vary intensity clause by
    clause for exactly this reason -- it is what makes a line sound
    delivered rather than read.
    """
    if not boundaries or len(gains) != len(boundaries) + 1 or len(samples) == 0:
        return samples

    # The level of each region, as a piecewise-constant curve. This has to
    # fill every region: setting only the transition windows leaves the
    # level in between at the base value, so every sentence but the first
    # keeps the same loudness.
    edges = [0.0] + list(boundaries) + [len(samples) / sample_rate]
    envelope = np.empty(len(samples), dtype=np.float32)
    for index in range(len(gains)):
        start = max(0, min(int(edges[index] * sample_rate), len(samples)))
        end = max(0, min(int(edges[index + 1] * sample_rate), len(samples)))
        envelope[start:end] = gains[index]

    # Then smooth the steps so the level does not jump at a boundary.
    ramp = max(2, int(sample_rate * ramp_ms / 1000.0))
    for index, boundary in enumerate(boundaries):
        center = int(boundary * sample_rate)
        start = max(0, center - ramp // 2)
        end = min(len(samples), center + ramp // 2)
        if end <= start:
            continue
        # Raised cosine, so the gain changes smoothly instead of stepping.
        t = np.linspace(0.0, 1.0, end - start, dtype=np.float32)
        weight = 0.5 - 0.5 * np.cos(np.pi * t)
        envelope[start:end] = (
            gains[index] * (1.0 - weight) + gains[index + 1] * weight
        )

    return (samples * envelope).astype(np.float32)


def to_wav_bytes(samples: np.ndarray, sample_rate: int) -> bytes:
    """Encode float samples in [-1, 1] as 16-bit PCM WAV bytes.

    The scale factor is not optional. Casting a float in [-1, 1] straight to
    int16 truncates every sample toward zero, which produces a WAV of the
    right length that contains nothing but silence.
    """
    pcm = np.clip(np.asarray(samples, dtype=np.float32) * 32767.0, -32768, 32767)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm.astype(np.int16).tobytes())
    return buf.getvalue()


class KokoroTTS:
    """Local Kokoro TTS wrapper.

    Downloads the model on first use (one-time cost), then runs entirely
    offline. Inference is CPU-only and comfortably faster than realtime.
    """

    def __init__(self):
        s = get_settings()
        self.cache_dir = s.kokoro_model_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.model_path = self.cache_dir / KOKORO_MODEL_FILE
        self.voices_path = self.cache_dir / KOKORO_VOICES_FILE
        self.speed = s.kokoro_speed
        self.sentence_pause = s.kokoro_sentence_pause
        self.clause_pause = s.kokoro_clause_pause
        self.expression_enabled = s.kokoro_expression_enabled
        self.pitch_variation = s.kokoro_pitch_variation
        self.gain_variation_db = s.kokoro_gain_variation_db
        self._kokoro = None

    # ── model plumbing ────────────────────────────────────────────────────
    def _download_assets(self) -> None:
        """Fetch the model and the voice pack if they are not cached."""
        s = get_settings()
        for url, dest in (
            (s.kokoro_model_url, self.model_path),
            (s.kokoro_voices_url, self.voices_path),
        ):
            if dest.exists() and dest.stat().st_size > 0:
                continue
            logger.info("kokoro_downloading_asset", dest=str(dest))
            tmp = dest.with_suffix(dest.suffix + ".part")
            urllib.request.urlretrieve(url, tmp)
            tmp.replace(dest)

    def _ensure_model(self):
        """Load the Kokoro model, downloading the assets if needed."""
        if self._kokoro is not None:
            return self._kokoro

        self._download_assets()
        try:
            from kokoro_onnx import Kokoro  # type: ignore
        except ImportError as e:
            raise ImportError(
                "kokoro-onnx is not installed. Add 'kokoro-onnx' to "
                "requirements.txt and rebuild the backend image, or set "
                "TTS_PROVIDER=minimax."
            ) from e

        logger.info("kokoro_loading_model", model=str(self.model_path))
        self._kokoro = Kokoro(str(self.model_path), str(self.voices_path))
        logger.info(
            "kokoro_model_ready",
            voices=len(self._kokoro.get_voices()),
            model_mb=round(self.model_path.stat().st_size / 1e6, 1),
        )
        return self._kokoro

    # ── rendering ─────────────────────────────────────────────────────────
    def _render_flat(self, text: str, voice_id: str) -> tuple[np.ndarray, int]:
        """One continuous render, exactly as the model produces it."""
        kokoro = self._ensure_model()
        samples, sample_rate = kokoro.create(
            text,
            voice=voice_id,
            speed=self.speed,
            lang=lang_for_voice(voice_id),
            sentence_pause=self.sentence_pause,
            clause_pause=self.clause_pause,
        )
        return samples, sample_rate

    def _render_expressive(
        self, text: str, voice_id: str
    ) -> tuple[np.ndarray, int]:
        """One continuous render, with the expression layered on top.

        The first version of this rendered each sentence separately, so
        each could get its own pace and loudness. MEASURED: that made the
        delivery flatter, not livelier -- f0 spread fell from 41.7 Hz to
        22.6 Hz on the test paragraph.

        The reason is how Kokoro works. The model's style vector is chosen
        by PHONEME COUNT, so a long utterance draws a style row trained
        for long, varied speech while a short sentence draws a flatter
        one. Rendering sentence by sentence also resets the intonation arc
        at every stop. The model's own continuous render is the expressive
        one, so the expression has to be added on top of it, not instead
        of it.

        What is added:
          - a per-sentence gain envelope, so the loudness moves the way a
            person's does instead of holding one level
          - a pitch shift on the closing cadence, which is where a
            listener reads the feeling of a line

        The wobble per sentence is deterministic (see sentence_wobble), so
        the same reply always sounds the same.
        """
        kokoro = self._ensure_model()
        style = kokoro.get_voice_style(voice_id)
        lang = lang_for_voice(voice_id)

        samples, sample_rate, timings = kokoro.create_timed(
            text,
            voice=style,
            speed=self.speed,
            lang=lang,
            sentence_pause=self.sentence_pause,
            clause_pause=self.clause_pause,
        )
        samples = np.asarray(samples, dtype=np.float32)

        boundaries = sentence_boundaries(timings)
        sentences = split_sentences(text)

        # ── per-sentence loudness ───────────────────────────────────────
        if self.gain_variation_db and boundaries and sentences:
            # One gain per region: the boundaries split the audio into
            # len(boundaries) + 1 regions, and the last one is whatever
            # follows the final mark (usually just the trailing pause).
            gains = []
            for index in range(len(boundaries) + 1):
                seed = sentences[index] if index < len(sentences) else text
                wobble = sentence_wobble(voice_id, seed, index)
                gains.append(
                    10.0 ** ((self.gain_variation_db * wobble) / 20.0)
                )
            samples = apply_sentence_gains(
                samples, sample_rate, boundaries, gains
            )

        # ── closing cadence ─────────────────────────────────────────────
        if self.pitch_variation and len(boundaries) >= 1:
            last_wobble = sentence_wobble(
                voice_id, sentences[-1] if sentences else text, len(sentences) - 1
            )
            start = (
                int(boundaries[-2] * sample_rate)
                if len(boundaries) >= 2
                else 0
            )
            shifted = shift_tail_pitch(
                samples[start:], sample_rate, self.pitch_variation * last_wobble
            )
            samples = np.concatenate([samples[:start], shifted]).astype(np.float32)

        return samples, sample_rate

    def _synthesize_sync(self, text: str, voice_id: str) -> bytes:
        if voice_id not in {v["id"] for v in DEFAULT_VOICES}:
            raise ValueError(
                f"Unknown Kokoro voice: {voice_id}. "
                f"Available: {[v['id'] for v in DEFAULT_VOICES]}"
            )

        if self.expression_enabled:
            samples, sample_rate = self._render_expressive(text, voice_id)
        else:
            samples, sample_rate = self._render_flat(text, voice_id)

        return to_wav_bytes(samples, sample_rate)

    # ── public API ────────────────────────────────────────────────────────
    async def synthesize(self, text: str, voice_id: str, **_kwargs: Any) -> bytes:
        """Synthesize text to WAV audio bytes."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None, self._synthesize_sync, text, voice_id
        )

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
        return [
            {
                "id": v["id"],
                "name": v["name"],
                "gender": v["gender"],
                "provider": "kokoro",
            }
            for v in DEFAULT_VOICES
        ]


# Singleton
_kokoro: KokoroTTS | None = None


def get_kokoro_tts() -> KokoroTTS:
    global _kokoro
    if _kokoro is None:
        _kokoro = KokoroTTS()
    return _kokoro
