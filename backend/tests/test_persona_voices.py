"""Persona voice regression tests.

Two things must hold for every persona preset:

1. The voice ids are REAL ids from the provider catalogue that will use
   them. A MiniMax id in the local column makes Kokoro raise
   "Unknown Kokoro voice"; an id that no longer exists fails at synthesis
   time.
2. The MiniMax voice and the local Kokoro fallback have the SAME gender.
   In auto mode the MiniMax voice is primary, but when MiniMax is
   unavailable the local voice is what actually speaks — so a mismatch
   would flip the character's gender mid-conversation.
"""
from __future__ import annotations

from app.core.config import get_settings
from app.services.kokoro_tts import DEFAULT_VOICES as KOKORO_VOICES
from app.services.minimax_voice_catalogue import (
    MINIMAX_VOICE_DESCRIPTIONS,
    MINIMAX_VOICE_GENDER,
)
from app.services.persona_presets import PERSONA_PRESETS
from app.services.tts import apply_persona_voices, is_local_voice


def _minimax_gender(voice_id: str) -> str | None:
    """Gender from the MiniMax catalogue.

    The catalogue is generated from the live Get Voice API, whose
    descriptions state the gender outright. That is authoritative in a way
    a display name is not -- "English_captivating_female" versus the real
    "English_captivating_female1" is exactly the kind of thing a name
    cannot be trusted to catch.
    """
    return MINIMAX_VOICE_GENDER.get(voice_id)


def _local_gender(voice_id: str) -> str | None:
    for v in KOKORO_VOICES:
        if v["id"] == voice_id:
            return v.get("gender")
    return None


class FakeTwin:
    """Minimal stand-in for the Twin ORM row (attribute access is enough)."""

    def __init__(self) -> None:
        self.minimax_voice_id = None
        self.minimax_voice_name = None
        self.local_voice_id = None
        self.local_voice_name = None
        self.current_voice_id = None
        self.current_voice_name = None


class TestPresetVoiceIdsAreReal:
    def test_every_minimax_hint_exists_in_the_catalogue(self):
        """Persona hints must be real MiniMax voices.

        The catalogue is generated from the live Get Voice API, so a hint
        that is not in it is an id MiniMax will reject at synthesis time
        -- which is how "English_captivating_female" (the real id is
        "English_captivating_female1") reached a preset.
        """
        for slug, preset in PERSONA_PRESETS.items():
            hint = preset.get("voice_hint")
            if hint is None:
                continue
            assert _minimax_gender(hint) is not None, (
                f"{slug}: voice_hint {hint!r} is not a known MiniMax voice"
            )

    def test_every_minimax_hint_has_a_description(self):
        """A voice the catalogue cannot describe cannot be vetted."""
        for slug, preset in PERSONA_PRESETS.items():
            hint = preset.get("voice_hint")
            if hint is None:
                continue
            assert MINIMAX_VOICE_DESCRIPTIONS.get(hint), (
                f"{slug}: voice_hint {hint!r} has no description in the catalogue"
            )

    def test_every_local_hint_exists_in_the_catalogue(self):
        for slug, preset in PERSONA_PRESETS.items():
            hint = preset.get("local_voice_hint")
            if hint is None:
                continue
            assert _local_gender(hint) is not None, (
                f"{slug}: local_voice_hint {hint!r} is not a known Kokoro voice"
            )

    def test_minimax_hints_are_not_local_ids(self):
        """A local id in the MiniMax slot would be rejected by MiniMax."""
        for slug, preset in PERSONA_PRESETS.items():
            hint = preset.get("voice_hint")
            if hint is None:
                continue
            assert not is_local_voice(hint), (
                f"{slug}: voice_hint {hint!r} belongs to the local catalogue"
            )


class TestGenderSurvivesFallback:
    def test_preset_genders_match(self):
        for slug, preset in PERSONA_PRESETS.items():
            mini = preset.get("voice_hint")
            local = preset.get("local_voice_hint")
            if mini is None or local is None:
                continue
            assert _minimax_gender(mini) == _local_gender(local), (
                f"{slug}: MiniMax voice {mini!r} is "
                f"{_minimax_gender(mini)} but the local fallback {local!r} is "
                f"{_local_gender(local)} — the character would change gender "
                f"when the cloud provider is unavailable"
            )

    def test_spider_man_is_male(self):
        """Peter Parker is a guy — both his voices must be male."""
        preset = PERSONA_PRESETS["spider-man"]
        assert _minimax_gender(preset["voice_hint"]) == "male"
        assert _local_gender(preset["local_voice_hint"]) == "male"


class TestCharacterGenderMatchesVoice:
    """A character must not speak in a voice of the wrong gender.

    Wonder Woman and the pirate-era Spider-Man films aside, every preset
    here is a specific human character, and the voice has to match the
    character -- in BOTH providers, since the fallback is what actually
    speaks when the cloud provider is unavailable.
    """

    CHARACTER_GENDER = {
        "spider-man": "male",
        "batman": "male",
        "iron-man": "male",
        "wonder-woman": "female",
        "doctor-who": "male",
        "gandalf": "male",
        "jack-sparrow": "male",
        "sherlock": "male",
    }

    def test_every_preset_has_an_expected_character_gender(self):
        assert set(self.CHARACTER_GENDER) == set(PERSONA_PRESETS) - {"default"}

    def test_character_gender_matches_both_voice_genders(self):
        for slug, expected in self.CHARACTER_GENDER.items():
            preset = PERSONA_PRESETS[slug]
            assert _minimax_gender(preset["voice_hint"]) == expected, (
                f"{slug}: MiniMax voice {preset['voice_hint']!r} is "
                f"{_minimax_gender(preset['voice_hint'])}, expected {expected}"
            )
            assert _local_gender(preset["local_voice_hint"]) == expected, (
                f"{slug}: local voice {preset['local_voice_hint']!r} is "
                f"{_local_gender(preset['local_voice_hint'])}, expected {expected}"
            )

    def test_each_male_character_has_a_distinct_male_voice(self):
        """Distinct voices so switching persona sounds like a different person."""
        mini = [PERSONA_PRESETS[s]["voice_hint"] for s, g in self.CHARACTER_GENDER.items() if g == "male"]
        local = [PERSONA_PRESETS[s]["local_voice_hint"] for s, g in self.CHARACTER_GENDER.items() if g == "male"]
        assert len(set(mini)) == len(mini), f"duplicate MiniMax voices among male characters: {mini}"
        assert len(set(local)) == len(local), f"duplicate local voices among male characters: {local}"


class TestApplyPersonaVoices:
    def test_sets_both_provider_columns(self):
        twin = FakeTwin()
        apply_persona_voices(
            twin,
            minimax_voice_id="English_Jovialman",
            local_voice_id="am_puck",
        )
        assert twin.minimax_voice_id == "English_Jovialman"
        assert twin.local_voice_id == "am_puck"
        assert twin.current_voice_id == "English_Jovialman"

    def test_never_cross_files_the_two_catalogues(self):
        twin = FakeTwin()
        apply_persona_voices(
            twin,
            minimax_voice_id="English_Jovialman",
            local_voice_id="am_puck",
        )
        assert not is_local_voice(twin.minimax_voice_id)
        assert is_local_voice(twin.local_voice_id)

    def test_minimax_id_is_not_written_to_the_local_column(self):
        """The bug that made Kokoro raise 'Unknown Kokoro voice'."""
        twin = FakeTwin()
        apply_persona_voices(twin, minimax_voice_id="English_Jovialman")
        assert twin.local_voice_id is None

    def test_local_id_is_not_written_to_the_minimax_column(self):
        twin = FakeTwin()
        apply_persona_voices(twin, local_voice_id="am_puck")
        assert twin.minimax_voice_id is None
        assert twin.current_voice_id == "am_puck"

    def test_presets_apply_cleanly_for_every_slug(self):
        for slug, preset in PERSONA_PRESETS.items():
            if preset.get("voice_hint") is None:
                continue
            twin = FakeTwin()
            apply_persona_voices(
                twin,
                minimax_voice_id=preset["voice_hint"],
                local_voice_id=preset.get("local_voice_hint"),
            )
            assert twin.minimax_voice_id == preset["voice_hint"], slug
            assert twin.local_voice_id == preset["local_voice_hint"], slug


class TestLocalVoiceCatalogue:
    """The local catalogue is the app's own, so it can be checked offline."""

    def test_every_local_voice_declares_a_gender(self):
        for v in KOKORO_VOICES:
            assert v.get("gender") in ("male", "female"), (
                f"{v['id']}: gender must be 'male' or 'female', got {v.get('gender')!r}"
            )

    def test_voice_ids_follow_the_kokoro_naming_convention(self):
        """<accent><gender>_<name> -- 'a' American, 'b' British, f/m gender.

        The accent letter is what decides the espeak voice code, so a wrong
        one makes the voice sound like the wrong country.
        """
        for v in KOKORO_VOICES:
            voice_id = v["id"]
            assert len(voice_id) > 2 and voice_id[0] in "ab", (
                f"{voice_id}: first letter must be the accent ('a' US, 'b' GB)"
            )
            assert voice_id[1] == v["gender"][0], (
                f"{voice_id}: second letter must match the declared gender"
            )

    def test_british_voices_map_to_the_british_espeak_voice(self):
        from app.services.kokoro_tts import lang_for_voice

        assert lang_for_voice("am_puck") == "en-us"
        assert lang_for_voice("af_heart") == "en-us"
        assert lang_for_voice("bm_george") == "en-gb"
        assert lang_for_voice("bf_emma") == "en-gb"

    def test_default_local_voice_is_in_the_catalogue(self):
        from app.services.tts import DEFAULT_VOICES

        voice_id = DEFAULT_VOICES["kokoro"][0]
        assert voice_id in {v["id"] for v in KOKORO_VOICES}
        assert _local_gender(voice_id) == "female"
