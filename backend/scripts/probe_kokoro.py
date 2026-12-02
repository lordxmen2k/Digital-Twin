"""Probe the local Kokoro runtime: download the model, prove it speaks, measure it.

Answers three questions before any of this is wired into the app:
  1. Does espeak-ng phonemization work inside the container?
  2. How fast is inference on this CPU (real-time factor)?
  3. How expressive is each candidate voice? (f0 spread, loudness movement)

    cd /app/backend && PYTHONPATH=. python3 scripts/probe_kokoro.py
"""
from __future__ import annotations

import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

MODEL_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
    "model-files-v1.1/kokoro-v1.0.onnx"
)
VOICES_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
    "model-files-v1.1/voices-v1.0.bin"
)

TEXT = (
    "Webby, you know what? I was late again. Aunt May was worried sick. "
    "I mean, who wouldn't be? The good thing is, I finally told her the truth."
)

CANDIDATES = [
    "am_puck",
    "am_michael",
    "am_fenrir",
    "am_echo",
    "am_eric",
    "af_heart",
    "af_bella",
    "af_nicole",
    "bm_george",
    "bm_fable",
    "bm_lewis",
    "bm_daniel",
]


def download(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"  cached  {dest.name} ({dest.stat().st_size / 1e6:.1f} MB)")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"  fetch   {dest.name} ...")
    start = time.time()
    urllib.request.urlretrieve(url, dest)
    print(f"  done    {dest.name} ({dest.stat().st_size / 1e6:.1f} MB in {time.time() - start:.1f}s)")
    return dest


def analyse(samples, sample_rate: int) -> dict:
    import librosa
    import numpy as np

    y = np.asarray(samples, dtype=np.float32)
    f0, voiced_flag, _ = librosa.pyin(
        y, fmin=librosa.note_to_hz("C2"), fmax=librosa.note_to_hz("C5"), sr=sample_rate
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
        "duration": len(y) / sample_rate,
    }


def main() -> int:
    from app.core.config import get_settings

    settings = get_settings()
    cache = Path(settings.kokoro_model_dir)
    print("=" * 92)
    print(f"Cache dir: {cache}")
    print("=" * 92)
    model = download(MODEL_URL, cache / "kokoro-v1.0.onnx")
    voices = download(VOICES_URL, cache / "voices-v1.0.bin")

    print()
    print("espeak-ng:")
    import espeakng_loader

    print(f"  library: {espeakng_loader.get_library_path()}")
    print(f"  data:    {espeakng_loader.get_data_path()}")

    print()
    print("Loading model (this is the slow part)...")
    start = time.time()
    from kokoro_onnx import Kokoro

    kokoro = Kokoro(str(model), str(voices))
    print(f"  loaded in {time.time() - start:.1f}s")
    available = kokoro.get_voices()
    print(f"  voices available: {len(available)}")

    print()
    print("=" * 92)
    print("Round-trip render")
    print("=" * 92)
    samples, sr = kokoro.create("Hello, this is Kokoro speaking.", voice="am_puck", speed=1.0)
    print(f"  {len(samples)} samples @ {sr} Hz = {len(samples) / sr:.2f}s")

    print()
    print("=" * 92)
    print("Per-voice expression profile (same paragraph, defaults)")
    print("=" * 92)
    header = f"{'voice':<16s} {'f0_med':>7s} {'f0_std':>7s} {'f0_rng':>7s} {'voiced':>7s} {'rms_cv':>7s} {'dur':>6s} {'RTF':>6s}"
    print(header)
    print("-" * len(header))
    for vid in CANDIDATES:
        if vid not in available:
            print(f"{vid:<16s} NOT IN MODEL")
            continue
        t0 = time.time()
        samples, sr = kokoro.create(TEXT, voice=vid, speed=1.0, lang="en-us")
        elapsed = time.time() - t0
        m = analyse(samples, sr)
        rtf = elapsed / max(0.01, m["duration"])
        print(
            f"{vid:<16s} {m['f0_median']:>7.1f} {m['f0_std']:>7.1f} {m['f0_range']:>7.1f} "
            f"{m['voiced']:>6.0%} {m['rms_cv']:>7.3f} {m['duration']:>6.1f} {rtf:>6.2f}"
        )

    print()
    print("=" * 92)
    print("Pause + speed levers on am_puck")
    print("=" * 92)
    for sentence_pause, clause_pause in [(0.25, 0.1), (0.45, 0.2), (0.7, 0.3)]:
        samples, sr = kokoro.create(
            TEXT, voice="am_puck", speed=1.0, lang="en-us",
            sentence_pause=sentence_pause, clause_pause=clause_pause,
        )
        m = analyse(samples, sr)
        print(
            f"  sentence_pause={sentence_pause:<5} clause_pause={clause_pause:<5} "
            f"f0_std={m['f0_std']:>6.1f} rms_cv={m['rms_cv']:>6.3f} dur={m['duration']:>5.1f}"
        )

    for speed in (0.9, 1.0, 1.1):
        samples, sr = kokoro.create(TEXT, voice="am_puck", speed=speed, lang="en-us")
        m = analyse(samples, sr)
        print(
            f"  speed={speed:<5}                          "
            f"f0_std={m['f0_std']:>6.1f} rms_cv={m['rms_cv']:>6.3f} dur={m['duration']:>5.1f}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
