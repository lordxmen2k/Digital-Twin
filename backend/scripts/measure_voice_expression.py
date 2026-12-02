"""Measure how EXPRESSIVE a voice is, and compare render strategies.

"Lacks emotion / sounds too uniform" is measurable: flat speech has a
narrow pitch range, a pitch curve that never moves, and per-sentence
loudness that never moves. This harness renders the same paragraph several
ways and reports the numbers.

Metrics (computed on the rendered audio with librosa's pyin F0 tracker):

  f0_median     the centre of the voice's pitch
  f0_std        raw pitch spread
  f0_range      p5..p95 spread of pitch
  f0_smooth_std std of the SMOOTHED pitch curve -- the headline "does the
                pitch actually MOVE" number, with frame-level jitter removed
  voiced        fraction of frames with a detected pitch
  rms_cv        coefficient of variation of per-frame loudness -- how much
                the delivery MOVES in volume rather than staying flat
  duration      total seconds

    cd /app/backend && PYTHONPATH=. python3 scripts/measure_voice_expression.py [voice_id]
"""
from __future__ import annotations

import io
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TEXT = (
    "Webby, you know what? I was late again. Aunt May was worried sick. "
    "I mean, who wouldn't be? The good thing is, I finally told her the "
    "truth. And honestly? It felt great."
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


def sentence_rms_cv(y: np.ndarray, sr: int, boundaries: list[float]) -> float:
    """How much the loudness MOVES from one sentence to the next.

    The whole-utterance rms cv is dominated by the pause structure, so it
    cannot see a per-sentence loudness change. This measures the RMS of
    each sentence region and takes the coefficient of variation across
    them.

    The boundaries come from the model's own phoneme timings. Splitting the
    audio on silence instead does NOT work: the model's pauses are not
    quiet enough for a silence detector to find them, which splits a
    four-sentence reply into two chunks and hides the effect entirely.
    """
    if len(boundaries) < 2:
        return 0.0

    edges = [0.0] + list(boundaries)
    levels = []
    for index in range(len(edges) - 1):
        start = int(edges[index] * sr)
        end = int(edges[index + 1] * sr)
        if end - start < int(0.15 * sr):
            continue
        segment = y[start:end]
        levels.append(float(np.sqrt(np.mean(segment ** 2))))
    if len(levels) < 2:
        return 0.0
    mean = float(np.mean(levels))
    if mean <= 0:
        return 0.0
    return float(np.std(levels) / mean)


def analyse(wav_bytes: bytes, boundaries: list[float] | None = None) -> dict:
    import librosa

    with wave.open(io.BytesIO(wav_bytes)) as r:
        rate = r.getframerate()
        n_ch = r.getnchannels()
        raw = r.readframes(r.getnframes())

    y = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if n_ch > 1:
        y = y.reshape(-1, n_ch).mean(axis=1)

    f0, voiced_flag, _ = librosa.pyin(
        y,
        fmin=librosa.note_to_hz("C2"),
        fmax=librosa.note_to_hz("C5"),
        sr=rate,
    )
    voiced = f0[voiced_flag]
    voiced = voiced[np.isfinite(voiced)]

    # The pitch curve over time, with unvoiced gaps filled in, then smoothed.
    # Its spread is what says whether the delivery MOVES or holds one note.
    # A median filter (not a mean) so an octave error does not drag the
    # whole curve with it.
    from scipy.ndimage import median_filter

    curve = f0.copy()
    curve[~np.isfinite(curve)] = np.nan
    if np.any(np.isfinite(curve)):
        filled = np.interp(
            np.arange(len(curve)),
            np.flatnonzero(np.isfinite(curve)),
            curve[np.isfinite(curve)],
        )
        smoothed = median_filter(filled, size=25)
        smooth_std = float(np.std(smoothed))
    else:
        smooth_std = 0.0

    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=1024)[0]
    rms_cv = float(np.std(rms) / np.mean(rms)) if np.mean(rms) > 0 else 0.0

    return {
        "f0_median": float(np.median(voiced)) if len(voiced) else 0.0,
        "f0_std": float(np.std(voiced)) if len(voiced) else 0.0,
        "f0_range": float(np.percentile(voiced, 95) - np.percentile(voiced, 5))
        if len(voiced)
        else 0.0,
        "f0_smooth_std": smooth_std,
        "voiced": len(voiced) / max(1, len(f0)),
        "rms_cv": rms_cv,
        "sent_rms_cv": sentence_rms_cv(y, rate, boundaries or []),
        "duration": len(y) / rate,
    }


HEADER = (
    f"{'render':<34s} {'f0_med':>7s} {'f0_std':>7s} {'f0_rng':>7s} "
    f"{'f0move':>7s} {'sentRMS':>7s} {'rms_cv':>7s} {'dur':>6s}"
)


def print_row(label: str, m: dict) -> None:
    print(
        f"{label:<34s} {m['f0_median']:>7.1f} {m['f0_std']:>7.1f} "
        f"{m['f0_range']:>7.1f} {m['f0_smooth_std']:>7.1f} "
        f"{m['sent_rms_cv']:>7.3f} {m['rms_cv']:>7.3f} {m['duration']:>6.1f}"
    )


def boundaries_for(
    model, text: str, voice_id: str, speed: float, sentence_pause: float, clause_pause: float
) -> list[float]:
    """Where each sentence ends, for one set of render settings.

    The pause lengths matter: the model lengthens the silence after a
    mark, which pushes every LATER mark's timing later too. So the
    boundaries for a render with 0.35s pauses are NOT the boundaries for a
    render with 0.25s pauses -- and analysing one against the other
    compares the wrong regions.
    """
    from app.services.kokoro_tts import lang_for_voice, sentence_boundaries

    _, _, timings = model.create_timed(
        text,
        voice=voice_id,
        speed=speed,
        lang=lang_for_voice(voice_id),
        sentence_pause=sentence_pause,
        clause_pause=clause_pause,
    )
    return sentence_boundaries(timings)


def main() -> int:
    voice_id = sys.argv[1] if len(sys.argv) > 1 else "am_puck"

    from app.services.kokoro_tts import KokoroTTS, get_kokoro_tts

    kokoro: KokoroTTS = get_kokoro_tts()
    model = kokoro._ensure_model()

    # One boundary set per pause configuration used below.
    boundaries = {
        (0.25, 0.10): boundaries_for(
            model, TEXT, voice_id, kokoro.speed, 0.25, 0.10
        ),
        (0.35, 0.12): boundaries_for(
            model, TEXT, voice_id, kokoro.speed, 0.35, 0.12
        ),
    }

    print("=" * 96)
    print(f"Voice: {voice_id}")
    print("=" * 96)
    print(HEADER)
    print("-" * len(HEADER))

    # ── baseline: the model rendering the whole paragraph in one pass ──────
    saved = (
        kokoro.expression_enabled,
        kokoro.pitch_variation,
        kokoro.gain_variation_db,
        kokoro.sentence_pause,
        kokoro.clause_pause,
    )
    kokoro.expression_enabled = False
    kokoro.sentence_pause = 0.25
    kokoro.clause_pause = 0.1
    flat = kokoro._synthesize_sync(TEXT, voice_id)
    print_row(
        "flat (one continuous render)", analyse(flat, boundaries[(0.25, 0.10)])
    )

    # ── how much of the movement is just longer pauses? ───────────────────
    kokoro.sentence_pause = 0.35
    kokoro.clause_pause = 0.12
    print_row(
        "flat + longer pauses",
        analyse(kokoro._synthesize_sync(TEXT, voice_id), boundaries[(0.35, 0.12)]),
    )

    # ── the expression layer, one lever at a time ─────────────────────────
    kokoro.expression_enabled = True

    kokoro.gain_variation_db, kokoro.pitch_variation = 0.0, 0.0
    print_row(
        "expression: pauses only",
        analyse(kokoro._synthesize_sync(TEXT, voice_id), boundaries[(0.35, 0.12)]),
    )

    kokoro.gain_variation_db, kokoro.pitch_variation = 1.5, 0.0
    print_row(
        "expression: + per-sentence gain",
        analyse(kokoro._synthesize_sync(TEXT, voice_id), boundaries[(0.35, 0.12)]),
    )

    kokoro.gain_variation_db, kokoro.pitch_variation = 0.0, 0.8
    print_row(
        "expression: + closing cadence",
        analyse(kokoro._synthesize_sync(TEXT, voice_id), boundaries[(0.35, 0.12)]),
    )

    kokoro.gain_variation_db, kokoro.pitch_variation = 1.5, 0.8
    print_row(
        "expression: both (shipped)",
        analyse(kokoro._synthesize_sync(TEXT, voice_id), boundaries[(0.35, 0.12)]),
    )

    # ── does more movement keep helping? ─────────────────────────────────
    kokoro.gain_variation_db, kokoro.pitch_variation = 3.0, 1.4
    print_row(
        "expression: aggressive",
        analyse(kokoro._synthesize_sync(TEXT, voice_id), boundaries[(0.35, 0.12)]),
    )

    (
        kokoro.expression_enabled,
        kokoro.pitch_variation,
        kokoro.gain_variation_db,
        kokoro.sentence_pause,
        kokoro.clause_pause,
    ) = saved

    print()
    print("=" * 96)
    print("Per-voice comparison (flat render)")
    print("=" * 96)
    print(HEADER)
    print("-" * len(HEADER))
    kokoro.expression_enabled = False
    for vid in CANDIDATES:
        try:
            vid_boundaries = boundaries_for(
                model, TEXT, vid, kokoro.speed, 0.25, 0.10
            )
            print_row(
                vid,
                analyse(kokoro._synthesize_sync(TEXT, vid), vid_boundaries),
            )
        except Exception as exc:  # noqa: BLE001
            print(f"{vid:<34s} ERROR {type(exc).__name__}: {exc}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
