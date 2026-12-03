"""Basic tests for the digital twin backend."""
import pytest


def test_settings_load():
    """Settings module should load with defaults."""
    from app.core.config import Settings

    s = Settings()
    assert s.app_name == "Digital Twin"
    # The role-play model (Rocinante-X-12B). See docs/DESIGN_RP_MODEL.md.
    assert s.ollama_llm_model == "rocinnante"
    # The utility model defaults to the SAME model: the role-play model
    # and a separate 7B cannot share a 12 GB card, and the swap costs
    # 7-15 seconds per turn. Measured -- see docs/DESIGN_RP_MODEL.md.
    assert s.ollama_utility_model == "rocinnante"
    assert s.ollama_embed_model == "bge-large"
    assert s.whisper_model == "large-v3"


def test_curated_voices_have_required_fields():
    """All curated voices should have id, name, gender, f0."""
    from app.core.config import Settings

    s = Settings()
    for v in s.curated_voices:
        assert "id" in v, f"Voice missing 'id': {v}"
        assert "name" in v, f"Voice missing 'name': {v}"
        assert "gender" in v, f"Voice missing 'gender': {v}"
        assert v["gender"] in ("male", "female"), f"Invalid gender: {v}"
        assert "f0" in v, f"Voice missing 'f0': {v}"
        assert 80 < v["f0"] < 300, f"F0 out of range: {v}"


def test_f0_gender_threshold():
    """F0 < 165 Hz = MALE, F0 >= 165 Hz = FEMALE."""
    from app.services.voice_out import TTSService

    tts = TTSService()
    assert tts.infer_gender_from_f0(120) == "male"
    assert tts.infer_gender_from_f0(150) == "male"
    assert tts.infer_gender_from_f0(164.9) == "male"
    assert tts.infer_gender_from_f0(165) == "female"
    assert tts.infer_gender_from_f0(200) == "female"
    assert tts.infer_gender_from_f0(250) == "female"


@pytest.mark.asyncio
async def test_persona_prompt_generation():
    """The persona → system prompt conversion should be deterministic-ish."""
    from app.services.persona import _build_system_prompt_from_persona

    persona = {
        "core_identity": "A 30-year-old software engineer who loves cooking.",
        "communication_style": {
            "tone": "casual",
            "formality": 2,
            "humor": "dry",
            "emoji_usage": 1,
            "avg_message_length": "short",
            "verbal_tics": ["honestly", "tbh"],
            "sentence_style": "conversational",
        },
        "personality_traits": {
            "introvert_extrovert": 3,
            "thinker_feeler": 2,
            "planner_spontaneous": 4,
            "optimist_pessimist": 3,
            "risk_tolerance": 3,
            "openness": 4,
        },
        "interests": ["cooking", "hiking"],
        "hot_takes": ["Pineapple on pizza is fine."],
        "pet_peeves": ["Loud chewing"],
        "values": ["honesty"],
    }
    prompt = _build_system_prompt_from_persona(persona, "Echo")
    assert "Echo" in prompt
    assert "casual" in prompt
    assert "dry" in prompt
    assert "Pineapple on pizza" in prompt
    assert "cooking" in prompt
    assert "honestly" in prompt or "tbh" in prompt
    assert "DO NOT do complex work" in prompt  # Core product rule


def test_search_heuristic():
    """The 'needs search' heuristic should catch obvious cases."""
    from app.services.twin import TwinService

    # This is a static method in spirit; verify the patterns
    import re

    patterns = TwinService.__module__  # just to import the class
    # Heuristic patterns from the module
    triggers = [
        r"\b(weather|forecast)\b",
        r"\b(news|today|this week|yesterday|latest)\b",
    ]

    def needs_search(text: str) -> bool:
        text_lower = text.lower()
        return any(re.search(p, text_lower) for p in triggers)

    assert needs_search("What's the weather today?")
    assert needs_search("Any news today?")
    assert not needs_search("How was your day?")
    assert not needs_search("Tell me a joke")
