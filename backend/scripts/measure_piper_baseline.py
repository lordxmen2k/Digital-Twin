"""Measure the OLD Piper voices with the same metrics as the Kokoro probe.

Kept so the swap can be reported as a number instead of an opinion: the
same paragraph, the same analysis, the old engine.

    cd /app/backend && PYTHONPATH=. python3 scripts/measure_piper_baseline.py
"""
from __future__ import annotations

import io
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TEXT = (
    "Webby, you know what? I was late again. Aunt May was worried sick. "
    "I mean, who wouldn't be? The good thing is, I finally told her the truth. "
    "And honestly? It felt great."
)

# The Piper voices that were actually assigned to personas.
VOICES = [
    "en_US-bryce-medium",
    "en_US-hfc_male-medium",
    "en_US-ryan-high",
    "en_US-norman-medium",
    "en_US-arctic-medium",
    "en_GB-alan-medium",
    "en_GB-northern_english_male-medium",
    "en_US-lessac-medium",
]


def analyse(wav_bytes: bytes) -> dict:
    import librosa
    import numpy as np

    with wave.open(io.BytesIO(wav_bytes)) as r:
        rate = r.getframerate()
        n_ch = r.getnchannels()
        raw = r.readframes(r.getnframes())

    y = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if n_ch > 1:
        y = y.reshape(-1, n_ch).mean(axis=1)

    f0, voiced_flag, _ = librosa.pyin(
        y, fmin=librosa.note_to_hz("C2"), fmax=librosa.note_to_hz("C5"), sr=rate
    )
    voiced = f0[voiced_flag]
    voiced = voiced[np.isfinite(voiced)]
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=1024)[0]
    rms_cv = float(np.std(rms) / np.mean(rms)) if np.mean(rms) > 0 else 0.0
    return {
        "f0_median": float(np.median(voiced)) if len(voiced) else 0.0,
        "f0_std": float(np.std(voiced)) if len(voiced) else 0.0,
        "f0_range": float(np.percentile(voiced, 95) - np.percentile(voiced, 5))
        if len(voiced)
        else 0.0,
        "voiced": len(voiced) / max(1, len(f0)),
        "rms_cv": rms_cv,
        "duration": len(y) / rate,
    }


def main() -> int:
    # Piper's settings were removed when Kokoro replaced it, and the service
    # wrapper reads them from config. This script is a one-off historical
    # measurement, so it loads the cached voice models directly.
    try:
        from piper import PiperVoice
    except ImportError:
        print(
            "piper-tts is no longer installed (Kokoro replaced it).\n"
            "This script is kept as the record of the old voice's numbers.\n"
            "To reproduce it: pip install piper-tts==1.8.0 and restore the"
            " cached voices under .cache/piper/."
        )
        return 0

    cache = Path("./.cache/piper")
    print("=" * 96)
    print(f"Piper cache: {cache}")
    print("=" * 96)

    header = (
        f"{'voice':<36s} {'f0_med':>7s} {'f0_std':>7s} {'f0_rng':>7s} "
        f"{'voiced':>7s} {'rms_cv':>7s} {'dur':>6s}"
    )
    print(header)
    print("-" * len(header))
    for vid in VOICES:
        onnx = cache / f"{vid}.onnx"
        config = cache / f"{vid}.onnx.json"
        if not onnx.exists():
            print(f"{vid:<36s} NOT CACHED")
            continue
        try:
            voice = PiperVoice.load(str(onnx), config_path=str(config))
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                voice.synthesize_wav(TEXT, w)
            m = analyse(buf.getvalue())
            print(
                f"{vid:<36s} {m['f0_median']:>7.1f} {m['f0_std']:>7.1f} {m['f0_range']:>7.1f} "
                f"{m['voiced']:>6.0%} {m['rms_cv']:>7.3f} {m['duration']:>6.1f}"
            )
        except Exception as exc:  # noqa: BLE001
            print(f"{vid:<36s} ERROR {type(exc).__name__}: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
