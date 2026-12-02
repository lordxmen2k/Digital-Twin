"""End-to-end verification of the voice-message transcription path.

This exercises the SAME call the Telegram bot makes:

    WhisperTranscriber.transcribe_bytes(audio_bytes, suffix=".ogg")

with audio produced by the local Piper TTS, encoded to OGG the way
Telegram encodes voice messages. A synthetic tone would NOT prove this
works: it decodes fine but transcribes to an empty string, which is a
different code path from the one that was broken.

Run inside the backend container:

    cd /app/backend && PYTHONPATH=. python3 scripts/verify_voice_in.py
"""
from __future__ import annotations

import asyncio
import io
import re
import tempfile
import wave
from pathlib import Path

PHRASE = "send me a picture of aunt may"
VOICE = "en_US-amy-medium"

STOPWORDS = {"a", "an", "the", "of", "to", "me", "my", "is", "it", "and"}


def _words(text: str) -> list[str]:
    return [
        w
        for w in re.findall(r"[a-z]+", text.lower())
        if w not in STOPWORDS and len(w) > 1
    ]


def _overlap(reference: str, hypothesis: str) -> float:
    ref = _words(reference)
    hyp = _words(hypothesis)
    if not ref:
        return 0.0
    return sum(1 for w in ref if w in hyp) / len(ref)


def synthesize_speech() -> bytes:
    """Real speech as WAV bytes, from the local Piper voice."""
    from app.services.piper_tts import get_piper_tts

    return asyncio.run(get_piper_tts().synthesize(PHRASE, VOICE))


def wav_to_ogg_vorbis(wav_bytes: bytes) -> bytes:
    """Re-encode WAV to an OGG container via soundfile (libsndfile)."""
    import soundfile as sf

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp.write(wav_bytes)
        wav_path = tmp.name
    try:
        data, rate = sf.read(wav_path, dtype="float32", always_2d=True)
        mono = data.mean(axis=1)
        out_path = str(Path(wav_path).with_suffix(".ogg"))
        sf.write(out_path, mono, rate, format="OGG", subtype="VORBIS")
        return Path(out_path).read_bytes()
    finally:
        Path(wav_path).unlink(missing_ok=True)
        Path(str(Path(wav_path).with_suffix(".ogg"))).unlink(missing_ok=True)


def wav_to_ogg_opus(wav_bytes: bytes) -> bytes | None:
    """Re-encode WAV to OGG/Opus -- the codec Telegram actually uses.

    Returns None when this build has no usable Opus encoder.
    """
    try:
        import av
        import numpy as np
    except Exception:
        return None

    if "libopus" not in av.codecs_available:
        return None

    try:
        with wave.open(io.BytesIO(wav_bytes)) as w:
            rate = w.getframerate()
            channels = w.getnchannels()
            pcm = w.readframes(w.getnframes())

        data = np.frombuffer(pcm, dtype=np.int16)
        if channels > 1:
            data = data.reshape(-1, channels).mean(axis=1).astype(np.int16)

        # libopus refuses to open at the source rate here — it wants
        # 48 kHz stereo, so resample into it with AudioResampler.
        out = io.BytesIO()
        container = av.open(out, mode="w", format="ogg")
        stream = container.add_stream("libopus", rate=48000)
        stream.layout = "stereo"
        resampler = av.AudioResampler(
            format=stream.format.name, layout="stereo", rate=stream.rate
        )

        samples = (data.astype(np.float32) / 32768.0).reshape(1, -1)
        frame = av.AudioFrame.from_ndarray(samples, format="fltp", layout="mono")
        frame.sample_rate = rate
        frame.pts = 0

        for resampled in resampler.resample(frame):
            for packet in stream.encode(resampled):
                container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
        container.close()
        return out.getvalue()
    except Exception as exc:
        print(f"[WARN] PyAV Opus encoder unusable here: {type(exc).__name__}: {exc}")
        return None


def wav_to_ogg_opus_soundfile(wav_bytes: bytes) -> bytes | None:
    """Try libsndfile's Opus writer (libsndfile >= 1.2)."""
    import soundfile as sf

    if "OPUS" not in sf.available_formats():
        return None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp.write(wav_bytes)
            wav_path = tmp.name
        try:
            data, rate = sf.read(wav_path, dtype="float32", always_2d=True)
            mono = data.mean(axis=1)
            out_path = str(Path(wav_path).with_suffix(".opus.ogg"))
            sf.write(out_path, mono, rate, format="OPUS")
            return Path(out_path).read_bytes()
        finally:
            Path(wav_path).unlink(missing_ok=True)
            Path(str(Path(wav_path).with_suffix(".opus.ogg"))).unlink(missing_ok=True)
    except Exception as exc:
        print(f"[WARN] soundfile Opus writer unusable here: {type(exc).__name__}: {exc}")
        return None


def main() -> int:
    from app.services.voice_in import WhisperTranscriber

    print("=" * 70)
    print("Digital Twin — voice input verification")
    print("=" * 70)

    import av
    import faster_whisper

    print(f"[INFO] av={av.__version__} faster-whisper={faster_whisper.__version__}")

    wav = synthesize_speech()
    print(f"[INFO] synthesized {len(wav)} bytes of speech via Piper ({VOICE})")

    payloads: list[tuple[str, bytes, str]] = [("wav", wav, ".wav")]

    ogg_vorbis = wav_to_ogg_vorbis(wav)
    payloads.append(("ogg/vorbis", ogg_vorbis, ".ogg"))

    opus = wav_to_ogg_opus_soundfile(wav)
    if opus is not None:
        payloads.append(("ogg/opus", opus, ".ogg"))
    else:
        opus = wav_to_ogg_opus(wav)
        if opus is None:
            print("[WARN] no usable Opus encoder here — OGG/Vorbis still covers the container path")
        else:
            payloads.append(("ogg/opus", opus, ".ogg"))

    transcriber = WhisperTranscriber()
    failures = 0

    for label, data, suffix in payloads:
        try:
            text = await_run(transcriber, data, suffix)
        except Exception as exc:
            print(f"[FAIL] {label}: transcription raised {type(exc).__name__}: {exc}")
            failures += 1
            continue

        score = _overlap(PHRASE, text)
        ok = score >= 0.5 and bool(text.strip())
        if ok:
            print(f"[PASS] {label}: {text!r} (word overlap {score:.0%})")
        else:
            print(f"[FAIL] {label}: {text!r} (word overlap {score:.0%})")
            failures += 1

    print("=" * 70)
    if failures:
        print(f"{failures} of {len(payloads)} voice-input checks FAILED")
    else:
        print(f"{len(payloads)}/{len(payloads)} voice-input checks passed")
    print("=" * 70)
    return 1 if failures else 0


def await_run(transcriber, data: bytes, suffix: str) -> str:
    return asyncio.run(transcriber.transcribe_bytes(data, suffix=suffix, language="en"))


if __name__ == "__main__":
    raise SystemExit(main())
