"""Local ASR using faster-whisper (CPU-friendly, runs on the 4070 Super box)."""
from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path

import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


class WhisperTranscriber:
    """faster-whisper wrapper for transcribing voice messages.

    Supports both file paths and audio bytes. Heavy model is loaded once.
    """

    def __init__(self):
        s = get_settings()
        self.model_name = s.whisper_model
        self.device = s.whisper_device
        self.compute_type = s.whisper_compute_type
        self.cache_dir = s.whisper_cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._model = None

    def _load_model(self):
        """Lazy-load the Whisper model. Heavy, so we do it once per process."""
        if self._model is not None:
            return self._model
        from faster_whisper import WhisperModel  # Heavy import, defer

        logger.info("loading_whisper_model", model=self.model_name, device=self.device)
        self._model = WhisperModel(
            self.model_name,
            device=self.device,
            compute_type=self.compute_type,
            download_root=str(self.cache_dir),
        )
        logger.info("whisper_model_loaded", model=self.model_name)
        return self._model

    async def transcribe_file(self, audio_path: str | Path, language: str = "en") -> str:
        """Transcribe a local audio file. Returns the text only."""
        model = self._load_model()
        audio_path = Path(audio_path)
        if not audio_path.exists():
            raise FileNotFoundError(f"Audio file not found: {audio_path}")

        loop = asyncio.get_event_loop()
        # faster-whisper is sync, run in executor to keep the event loop free
        segments, info = await loop.run_in_executor(
            None,
            lambda: model.transcribe(
                str(audio_path),
                language=language,
                beam_size=5,
                vad_filter=True,  # Skip silence for cleaner transcripts
            ),
        )
        # Concatenate all segment texts
        text_parts = [seg.text.strip() for seg in segments]
        full_text = " ".join(text_parts).strip()
        logger.debug(
            "whisper_transcribed",
            duration_s=info.duration,
            language=info.language,
            text_length=len(full_text),
        )
        return full_text

    async def transcribe_bytes(
        self, audio_bytes: bytes, suffix: str = ".ogg", language: str = "en"
    ) -> str:
        """Transcribe raw audio bytes. Telegram voice messages are OGG Opus."""
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=suffix, dir=self.cache_dir
        ) as tmp:
            tmp.write(audio_bytes)
            tmp_path = Path(tmp.name)
        try:
            return await self.transcribe_file(tmp_path, language=language)
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass

    async def transcribe_url(self, url: str, language: str = "en") -> str:
        """Download audio from a URL and transcribe it."""
        import httpx

        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.get(url)
            r.raise_for_status()
            audio_bytes = r.content
        suffix = ".ogg"
        if "mp3" in url.lower() or "mpeg" in r.headers.get("content-type", ""):
            suffix = ".mp3"
        elif "wav" in url.lower():
            suffix = ".wav"
        return await self.transcribe_bytes(audio_bytes, suffix=suffix, language=language)


# Singleton
_transcriber: WhisperTranscriber | None = None


def get_transcriber() -> WhisperTranscriber:
    global _transcriber
    if _transcriber is None:
        _transcriber = WhisperTranscriber()
    return _transcriber
