"""Tests for the MiniMax provider: error classification and the circuit
breaker.

The account reporting "insufficient balance" (error 1008) used to mean
every single message fired several doomed requests at MiniMax before
falling back to the local voice. Now the failure is classified, the
breaker opens, and the local voice is used immediately.
"""
from __future__ import annotations

import asyncio
import time

import pytest

from app.services.tts import UnifiedTTS
from app.services.voice_out import (
    BALANCE_ERROR_CODES,
    MiniMaxAccountError,
    TTSService,
)


class TestErrorClassification:
    def test_balance_codes_are_the_documented_ones(self):
        # 1008 insufficient balance, 2053 insufficient credit,
        # 2067 usage limit reached + auto consumption off,
        # 2057 wrong key type for this endpoint.
        assert 1008 in BALANCE_ERROR_CODES
        assert 2053 in BALANCE_ERROR_CODES
        assert 2067 in BALANCE_ERROR_CODES
        assert 2057 in BALANCE_ERROR_CODES

    def test_account_error_carries_the_status_code(self):
        err = MiniMaxAccountError(1008, "insufficient balance")
        assert err.status_code == 1008
        assert "1008" in str(err)

    def test_account_error_is_a_runtime_error(self):
        """It must still be caught by generic error handlers."""
        assert issubclass(MiniMaxAccountError, RuntimeError)


class TestCircuitBreaker:
    def _tts(self) -> UnifiedTTS:
        tts = UnifiedTTS()
        tts._provider = "auto"
        return tts

    def test_starts_open(self):
        assert self._tts().minimax_state == "ok"

    def test_opens_on_account_error(self):
        tts = self._tts()

        class Boom:
            async def synthesize(self, *a, **kw):
                raise MiniMaxAccountError(1008, "insufficient balance")

        tts._get_minimax = lambda: Boom()  # type: ignore[method-assign]
        tts._get_piper = lambda: _FakePiper()  # type: ignore[method-assign]

        audio = asyncio.run(
            tts.synthesize("hello", "English_Comedian", "en_US-bryce-medium")
        )
        assert audio == b"piper"
        assert "out of credit" in tts.minimax_state

    def test_stays_open_for_the_next_call(self):
        tts = self._tts()
        calls = {"n": 0}

        class Boom:
            async def synthesize(self, *a, **kw):
                calls["n"] += 1
                raise MiniMaxAccountError(1008, "insufficient balance")

        tts._get_minimax = lambda: Boom()  # type: ignore[method-assign]
        tts._get_piper = lambda: _FakePiper()  # type: ignore[method-assign]

        for _ in range(5):
            asyncio.run(
                tts.synthesize("hello", "English_Comedian", "en_US-bryce-medium")
            )

        # Only the FIRST call may have touched MiniMax. The rest go
        # straight to the local voice.
        assert calls["n"] == 1

    def test_reset_closes_the_breaker(self):
        tts = self._tts()
        tts._block_minimax("1008 insufficient balance")
        assert "out of credit" in tts.minimax_state
        tts.reset_minimax_breaker()
        assert tts.minimax_state == "ok"

    def test_breaker_expires_on_its_own(self):
        tts = self._tts()
        tts._minimax_blocked_until = time.monotonic() - 1
        assert tts.minimax_state == "ok"


class _FakePiper:
    async def synthesize(self, text, voice_id, **kw):
        return b"piper"

    async def synthesize_cached(self, text, voice_id, cache_key, **kw):
        return b"piper"


class TestVoiceCatalogue:
    def test_catalogue_is_populated(self):
        from app.services.minimax_voice_catalogue import MINIMAX_SYSTEM_VOICES

        assert len(MINIMAX_SYSTEM_VOICES) > 300

    def test_english_subset_is_complete(self):
        from app.services.minimax_voice_catalogue import english_voices

        english = english_voices()
        assert len(english) >= 45
        assert "English_Comedian" in english

    def test_list_voices_entries_have_the_fields_the_ui_needs(self):
        """The picker's TypeScript type is {id, name, gender, f0}."""
        voices = TTSService().list_voices()
        assert voices
        for v in voices:
            assert v["id"]
            assert v["name"]
            assert v["gender"] in ("male", "female")
            assert isinstance(v["f0"], (int, float))

    def test_list_voices_includes_catalogue_voices_not_just_curated(self):
        voices = {v["id"] for v in TTSService().list_voices()}
        # A catalogue voice that is NOT in the curated (audited f0) list.
        assert "English_Comedian" in voices
        assert "English_Whispering_girl" in voices
