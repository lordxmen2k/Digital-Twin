"""Tests for the local Kokoro TTS service.

These cover the parts that can be checked without the 325 MB model: the
sentence splitter, the deterministic prosody wobble, the accent mapping
and the DSP the expression layer runs on.

The synthesis path itself is verified by scripts/verify_persona_voices.py
and scripts/verify_voice_in.py, which need the model and a real Whisper.
"""
from __future__ import annotations

import io
import wave

import numpy as np
import pytest

from app.services.kokoro_tts import (
    DEFAULT_VOICES,
    apply_gain,
    apply_sentence_gains,
    lang_for_voice,
    sentence_boundaries,
    sentence_wobble,
    shift_tail_pitch,
    split_sentences,
    to_wav_bytes,
)


class TestSplitSentences:
    def test_splits_on_terminal_punctuation(self):
        assert split_sentences("One. Two! Three?") == ["One.", "Two!", "Three?"]

    def test_keeps_the_punctuation_with_its_sentence(self):
        for sentence in split_sentences("Hello there. How are you?"):
            assert sentence[-1] in ".!?…"

    def test_handles_an_ellipsis_as_a_boundary(self):
        assert split_sentences("Well... I suppose so.") == [
            "Well...",
            "I suppose so.",
        ]

    def test_a_sentence_without_terminators_is_kept_whole(self):
        assert split_sentences("no punctuation here") == ["no punctuation here"]

    def test_empty_text_yields_nothing(self):
        assert split_sentences("") == []
        assert split_sentences("   ") == []

    def test_blank_lines_between_sentences_do_not_create_empty_parts(self):
        assert split_sentences("One.\n\nTwo.") == ["One.", "Two."]


class TestSentenceWobble:
    def test_is_deterministic(self):
        """The same reply must always render the same way.

        The synthesized audio is cached on disk. A delivery that changed
        between reads would sound like the bot changed its mind mid-sentence.
        """
        first = sentence_wobble("am_puck", "Hello there.", 0)
        second = sentence_wobble("am_puck", "Hello there.", 0)
        assert first == second

    def test_stays_within_minus_one_to_one(self):
        for index in range(50):
            value = sentence_wobble("am_puck", f"Sentence number {index}.", index)
            assert -1.0 <= value <= 1.0

    def test_differs_between_sentences(self):
        values = {
            sentence_wobble("am_puck", f"Sentence {i}.", i) for i in range(20)
        }
        assert len(values) > 15, "the wobble is not actually varying"

    def test_differs_between_voices(self):
        """Two characters should not deliver the same line identically."""
        a = sentence_wobble("am_puck", "Same line.", 0)
        b = sentence_wobble("am_fenrir", "Same line.", 0)
        assert a != b

    def test_differs_between_positions_of_the_same_sentence(self):
        a = sentence_wobble("am_puck", "Same line.", 0)
        b = sentence_wobble("am_puck", "Same line.", 1)
        assert a != b


class TestLangForVoice:
    def test_american_voices(self):
        assert lang_for_voice("am_puck") == "en-us"
        assert lang_for_voice("af_heart") == "en-us"

    def test_british_voices(self):
        assert lang_for_voice("bm_george") == "en-gb"
        assert lang_for_voice("bf_emma") == "en-gb"


class TestApplyGain:
    def test_zero_db_is_a_no_op(self):
        samples = np.array([0.5, -0.5], dtype=np.float32)
        np.testing.assert_allclose(apply_gain(samples, 0.0), samples)

    def test_six_db_doubles_the_amplitude(self):
        samples = np.array([0.5, -0.25], dtype=np.float32)
        out = apply_gain(samples, 6.0)
        # 6 dB is a factor of 10^(6/20) ~= 1.9953.
        np.testing.assert_allclose(out, samples * (10.0 ** (6.0 / 20.0)), rtol=1e-6)

    def test_negative_db_attenuates(self):
        samples = np.array([1.0], dtype=np.float32)
        out = apply_gain(samples, -6.0)
        assert 0.49 < float(out[0]) < 0.51


class TestShiftTailPitch:
    def tone(self):
        """A steady 200 Hz tone -- a pitch shift must move its frequency."""
        sr = 24000
        t = np.arange(sr, dtype=np.float32) / sr
        return (0.5 * np.sin(2 * np.pi * 200.0 * t)).astype(np.float32), sr

    def test_zero_semitones_is_a_no_op(self):
        samples, sr = self.tone()
        np.testing.assert_allclose(shift_tail_pitch(samples, sr, 0.0), samples)

    def test_raises_the_pitch_of_the_tail(self):
        samples, sr = self.tone()
        shifted = shift_tail_pitch(samples, sr, 2.0)

        def dominant_freq(signal: np.ndarray) -> float:
            spectrum = np.abs(np.fft.rfft(signal))
            return float(np.fft.rfftfreq(len(signal), 1.0 / sr)[np.argmax(spectrum)])

        # Only the tail moves, so the frequency is measured there.
        tail_before = dominant_freq(samples[int(len(samples) * 0.8) :])
        tail_after = dominant_freq(shifted[int(len(shifted) * 0.8) :])
        # Two semitones up is a factor of 2^(2/12) ~= 1.122.
        assert tail_after / tail_before == pytest.approx(1.122, rel=0.05)

    def test_leaves_the_head_pitch_alone(self):
        """The head carries the speaker's baseline; only the tail moves."""
        samples, sr = self.tone()
        shifted = shift_tail_pitch(samples, sr, 2.0)
        head_len = int(len(samples) * 0.4)
        np.testing.assert_allclose(
            shifted[:head_len], samples[:head_len], atol=1e-6
        )

    def test_keeps_the_length(self):
        samples, sr = self.tone()
        shifted = shift_tail_pitch(samples, sr, 1.0)
        assert len(shifted) == len(samples)


class TestSentenceBoundaries:
    class _Timing:
        def __init__(self, phoneme: str, start: float, end: float) -> None:
            self.phoneme = phoneme
            self.start = start
            self.end = end

    def test_finds_the_end_of_every_sentence(self):
        timings = [
            self._Timing("h", 0.0, 0.1),
            self._Timing(".", 0.1, 0.2),
            self._Timing("h", 0.3, 0.4),
            self._Timing("?", 0.4, 0.5),
        ]
        assert sentence_boundaries(timings) == [0.2, 0.5]

    def test_ignores_clause_marks(self):
        timings = [
            self._Timing(",", 0.1, 0.2),
            self._Timing(".", 0.3, 0.4),
        ]
        assert sentence_boundaries(timings) == [0.4]

    def test_treats_an_ellipsis_as_a_boundary(self):
        timings = [self._Timing("…", 0.1, 0.2)]
        assert sentence_boundaries(timings) == [0.2]

    def test_no_marks_means_no_boundaries(self):
        assert sentence_boundaries([]) == []
        assert sentence_boundaries([self._Timing("h", 0.0, 0.1)]) == []


class TestApplySentenceGains:
    def test_each_region_gets_its_own_level(self):
        sr = 24000
        samples = np.ones(sr, dtype=np.float32)
        # One boundary at 0.5s -> two regions.
        out = apply_sentence_gains(samples, sr, [0.5], [1.0, 2.0])
        assert np.isclose(out[int(0.2 * sr)], 1.0, atol=0.05)
        assert np.isclose(out[int(0.8 * sr)], 2.0, atol=0.05)

    def test_every_region_gets_its_own_level(self):
        """More than one boundary.

        A single-boundary test cannot catch the bug where only the
        transition window is written and the level in between is left at
        the base value -- every sentence but the first then keeps the same
        loudness.
        """
        sr = 24000
        samples = np.ones(sr, dtype=np.float32)
        boundaries = [0.25, 0.5, 0.75]
        gains = [1.0, 2.0, 3.0, 4.0]
        out = apply_sentence_gains(samples, sr, boundaries, gains)
        assert np.isclose(out[int(0.1 * sr)], 1.0, atol=0.05)
        assert np.isclose(out[int(0.4 * sr)], 2.0, atol=0.05)
        assert np.isclose(out[int(0.65 * sr)], 3.0, atol=0.05)
        assert np.isclose(out[int(0.9 * sr)], 4.0, atol=0.05)

    def test_the_join_is_ramped_not_stepped(self):
        sr = 24000
        samples = np.ones(sr, dtype=np.float32)
        out = apply_sentence_gains(samples, sr, [0.5], [1.0, 2.0])
        jump = np.abs(np.diff(out))
        # A stepped gain would jump by a whole 1.0 in one sample.
        assert jump.max() < 0.05, f"gain stepped: max jump {jump.max()}"

    def test_every_join_is_ramped(self):
        sr = 24000
        samples = np.ones(sr, dtype=np.float32)
        out = apply_sentence_gains(samples, sr, [0.25, 0.5, 0.75], [1.0, 2.0, 3.0, 4.0])
        jump = np.abs(np.diff(out))
        assert jump.max() < 0.05, f"gain stepped: max jump {jump.max()}"

    def test_mismatched_counts_leave_the_audio_alone(self):
        samples = np.ones(1000, dtype=np.float32)
        out = apply_sentence_gains(samples, 24000, [0.5], [1.0])
        np.testing.assert_allclose(out, samples)

    def test_no_boundaries_leaves_the_audio_alone(self):
        samples = np.ones(1000, dtype=np.float32)
        out = apply_sentence_gains(samples, 24000, [], [1.0, 2.0])
        np.testing.assert_allclose(out, samples)


class TestToWavBytes:
    """The float -> PCM conversion.

    Casting a float in [-1, 1] straight to int16 truncates every sample
    toward zero, so the WAV comes out the right length and completely
    silent. These are the tests that would have caught it.
    """

    def test_a_quiet_signal_is_not_truncated_to_zero(self):
        samples = np.full(1000, 0.5, dtype=np.float32)
        wav = to_wav_bytes(samples, 24000)
        with wave.open(io.BytesIO(wav)) as r:
            raw = r.readframes(r.getnframes())
        pcm = np.frombuffer(raw, dtype=np.int16)
        assert pcm.max() > 1000, f"signal was truncated: max={pcm.max()}"
        assert np.all(pcm == pcm[0]), "the amplitude should be constant"

    def test_the_amplitude_scales_correctly(self):
        samples = np.full(100, 0.5, dtype=np.float32)
        wav = to_wav_bytes(samples, 24000)
        with wave.open(io.BytesIO(wav)) as r:
            raw = r.readframes(r.getnframes())
        pcm = np.frombuffer(raw, dtype=np.int16)
        assert abs(int(pcm[0]) - 0.5 * 32767) <= 1

    def test_samples_beyond_full_scale_are_clipped_not_wrapped(self):
        samples = np.array([5.0, -5.0, 0.0], dtype=np.float32)
        wav = to_wav_bytes(samples, 24000)
        with wave.open(io.BytesIO(wav)) as r:
            raw = r.readframes(r.getnframes())
        pcm = np.frombuffer(raw, dtype=np.int16)
        # Clipped to the int16 bounds, not wrapped around to the wrong sign.
        assert int(pcm[0]) == 32767
        assert int(pcm[1]) == -32768
        assert int(pcm[2]) == 0

    def test_the_header_describes_the_audio(self):
        samples = np.zeros(24000, dtype=np.float32)
        wav = to_wav_bytes(samples, 24000)
        assert wav[:4] == b"RIFF"
        with wave.open(io.BytesIO(wav)) as r:
            assert r.getnchannels() == 1
            assert r.getsampwidth() == 2
            assert r.getframerate() == 24000
            assert r.getnframes() == 24000


class TestVoiceCatalogue:
    def test_every_voice_has_a_display_name(self):
        for v in DEFAULT_VOICES:
            assert v.get("name"), f"{v['id']} has no display name"

    def test_voice_ids_are_unique(self):
        ids = [v["id"] for v in DEFAULT_VOICES]
        assert len(set(ids)) == len(ids), "duplicate voice ids in the catalogue"

    def test_catalogue_is_not_empty(self):
        assert len(DEFAULT_VOICES) >= 20
