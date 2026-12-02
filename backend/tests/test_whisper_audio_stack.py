"""Guard the PyAV / faster-whisper compatibility contract.

faster-whisper 1.2.1 (the latest release) calls

    av.open(input_file, mode="r", metadata_errors="ignore")

and PyAV 19.0.0 removed the ``metadata_errors`` keyword from
``av.open()``. With av>=19 every transcription raises

    TypeError: open() got an unexpected keyword argument 'metadata_errors'

before a single sample is decoded, which the Telegram bot surfaces to the
user as "Sorry, I couldn't understand the audio".

These tests are the regression guard for the ``av<19`` cap in
requirements.txt: they fail the moment the cap is lifted.
"""
from __future__ import annotations

import inspect
import re
from pathlib import Path

import av
import pytest

# PyAV removed av.open()'s metadata_errors keyword in 19.0.0.
MAX_AV_MAJOR = 19


def test_av_major_version_is_capped():
    major = int(re.match(r"(\d+)", av.__version__).group(1))
    assert major < MAX_AV_MAJOR, (
        f"av {av.__version__} is too new: faster-whisper 1.2.1 passes "
        f"metadata_errors= to av.open(), which PyAV removed in "
        f"{MAX_AV_MAJOR}.0.0. Every transcription would fail with "
        f"TypeError: open() got an unexpected keyword argument 'metadata_errors'."
    )


def test_av_open_accepts_metadata_errors():
    """The exact keyword faster-whisper passes."""
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp.write(b"")
        path = tmp.name
    try:
        # av.open must accept the kwarg. Whether the file is decodable is
        # irrelevant -- we are checking the signature, not the codec.
        try:
            with av.open(path, mode="r", metadata_errors="ignore"):
                pass
        except TypeError as exc:
            pytest.fail(f"av.open() rejects metadata_errors: {exc}")
        except Exception:
            # A decode error is fine: the keyword was accepted.
            pass
    finally:
        Path(path).unlink(missing_ok=True)


def test_faster_whisper_actually_passes_metadata_errors():
    """Pin the upstream behaviour this pin exists for.

    If a future faster-whisper stops passing the kwarg, this test tells
    us the av<19 cap can be relaxed.
    """
    from faster_whisper import audio as fw_audio

    source = inspect.getsource(fw_audio.decode_audio)
    assert "metadata_errors" in source, (
        "faster-whisper no longer passes metadata_errors to av.open(); the "
        "av<19 cap in requirements.txt may be relaxable"
    )


def test_faster_whisper_version_is_known():
    import faster_whisper

    assert faster_whisper.__version__ == "1.2.1", (
        f"faster-whisper {faster_whisper.__version__} is not the version this "
        f"dependency set was tested against"
    )
