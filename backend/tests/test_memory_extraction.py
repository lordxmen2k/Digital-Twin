"""Unit tests for the memory-extraction prompt, parser and service wiring.

The extraction path is the one place where a language model has to return
machine-readable output, and it runs on the local role-play model. These
tests pin down the two things that were measured and then got broken by
accident before:

  * the model is asked for FOUR keys, not six (six reliably produced "[]")
  * confidence and decay_rate are derived in Python, not asked for

They also pin the parsing contract, because a malformed reply must
degrade to "no memories", never to a crash.
"""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from types import SimpleNamespace

# Set test env BEFORE importing the app
os.environ.setdefault("MINIMAX_API_KEY", "test")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("DATABASE_URL_SYNC", "postgresql+psycopg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-please-change-for-prod-32-chars")

import pytest  # noqa: E402

from app.services.persona import (  # noqa: E402
    EXTRACTION_CATEGORIES,
    EXTRACTION_CONFIDENCE,
    EXTRACTION_DECAY_RATE,
    EXTRACTION_SCHEMA,
    PersonaService,
    build_extraction_prompt,
    parse_extraction,
)

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


# ----- The prompt -----


def test_prompt_states_todays_date():
    prompt = build_extraction_prompt("hello", "hi", NOW)
    assert "2026-12-03" in prompt
    assert "2026-12-02" in prompt  # "yesterday"


def test_prompt_pins_the_year_for_month_names():
    """The model resolved "last March" to 2023 without this."""
    prompt = build_extraction_prompt("hello", "hi", NOW)
    assert "that month of 2026" in prompt
    assert "2026-03-01" in prompt
    assert "NOT an earlier year" in prompt


def test_prompt_asks_for_exactly_four_keys():
    prompt = build_extraction_prompt("hello", "hi", NOW)
    for key in ("content", "category", "is_episodic", "event_date"):
        assert f'"{key}"' in prompt
    # confidence and decay_rate are derived in Python -- asking for them
    # is what made the six-key prompt fail.
    assert '"confidence"' not in prompt
    assert '"decay_rate"' not in prompt


def test_prompt_includes_both_sides_of_the_turn():
    prompt = build_extraction_prompt("I love pizza", "noted", NOW)
    assert "I love pizza" in prompt
    assert "noted" in prompt


def test_prompt_ends_with_the_empty_array_instruction():
    prompt = build_extraction_prompt("hello", "hi", NOW)
    assert "output an empty array: []" in prompt


# ----- The schema -----


def test_schema_is_an_array_of_four_key_objects():
    assert EXTRACTION_SCHEMA["type"] == "array"
    item = EXTRACTION_SCHEMA["items"]
    assert item["type"] == "object"
    assert set(item["required"]) == {"content", "category", "is_episodic", "event_date"}
    assert set(item["properties"]) == set(item["required"])


# ----- The parser -----


def test_parse_returns_empty_list_for_empty_array():
    assert parse_extraction("[]") == []


def test_parse_handles_a_plain_array():
    out = parse_extraction(
        '[{"content": "User loves pineapple pizza", "category": "preference",'
        ' "is_episodic": false, "event_date": null}]'
    )
    assert len(out) == 1
    assert out[0]["content"] == "User loves pineapple pizza"
    assert out[0]["category"] == "preference"
    assert out[0]["is_episodic"] is False
    assert out[0]["event_date"] is None


def test_parse_handles_fenced_json():
    out = parse_extraction(
        '```json\n[{"content": "User hates cilantro", "category": "preference",'
        ' "is_episodic": false, "event_date": null}]\n```'
    )
    assert len(out) == 1
    assert out[0]["content"] == "User hates cilantro"


def test_parse_degrades_to_empty_on_garbage():
    assert parse_extraction("I'm sorry, I can't help with that.") == []
    assert parse_extraction("") == []
    assert parse_extraction("not json at all {") == []


def test_parse_degrades_to_empty_on_a_json_object():
    """A dict is not a list of memories."""
    assert parse_extraction('{"content": "User likes tea"}') == []


def test_parse_drops_items_without_content():
    out = parse_extraction(
        '[{"category": "fact", "is_episodic": false, "event_date": null},'
        ' {"content": "   ", "category": "fact", "is_episodic": false, "event_date": null},'
        ' {"content": "User is a teacher", "category": "fact", "is_episodic": false,'
        ' "event_date": null}]'
    )
    assert len(out) == 1
    assert out[0]["content"] == "User is a teacher"


def test_parse_falls_back_to_fact_for_an_unknown_category():
    out = parse_extraction(
        '[{"content": "User is a teacher", "category": "vibes", "is_episodic": false,'
        ' "event_date": null}]'
    )
    assert out[0]["category"] == "fact"


def test_parse_keeps_a_known_category():
    out = parse_extraction(
        '[{"content": "User is a teacher", "category": "person", "is_episodic": false,'
        ' "event_date": null}]'
    )
    assert out[0]["category"] == "person"


def test_parse_derives_confidence():
    out = parse_extraction(
        '[{"content": "User is a teacher", "category": "fact", "is_episodic": false,'
        ' "event_date": null}]'
    )
    assert out[0]["confidence"] == EXTRACTION_CONFIDENCE


def test_parse_derives_decay_rate_for_semantic_memories():
    out = parse_extraction(
        '[{"content": "User is a teacher", "category": "fact", "is_episodic": false,'
        ' "event_date": null}]'
    )
    assert out[0]["decay_rate"] == 0.0


def test_parse_derives_decay_rate_for_episodic_memories():
    out = parse_extraction(
        '[{"content": "User moved to Seattle", "category": "event", "is_episodic": true,'
        ' "event_date": "2026-03-01"}]'
    )
    assert out[0]["decay_rate"] == EXTRACTION_DECAY_RATE


def test_parse_converts_the_event_date_to_a_datetime():
    out = parse_extraction(
        '[{"content": "User moved to Seattle", "category": "event", "is_episodic": true,'
        ' "event_date": "2026-03-01"}]'
    )
    assert isinstance(out[0]["event_date"], datetime)
    assert out[0]["event_date"].year == 2026
    assert out[0]["event_date"].month == 3
    assert out[0]["event_date"].day == 1


def test_parse_keeps_a_memory_whose_event_date_is_unparseable():
    """A broken date must not cost the fact."""
    out = parse_extraction(
        '[{"content": "User moved to Seattle", "category": "event", "is_episodic": true,'
        ' "event_date": "sometime in March"}]'
    )
    assert len(out) == 1
    assert out[0]["event_date"] is None


def test_parse_clears_the_event_date_for_a_non_episodic_memory():
    out = parse_extraction(
        '[{"content": "User is a teacher", "category": "fact", "is_episodic": false,'
        ' "event_date": "2026-03-01"}]'
    )
    assert out[0]["event_date"] is None
    assert out[0]["decay_rate"] == 0.0


def test_every_category_is_from_the_allowed_set():
    out = parse_extraction(
        '[{"content": "a", "category": "preference", "is_episodic": false,'
        ' "event_date": null}]'
    )
    assert out[0]["category"] in EXTRACTION_CATEGORIES


# ----- The service wiring -----


class _FakeLLM:
    """Records what the service asked for and returns a canned reply."""

    def __init__(self, reply: str):
        self.reply = reply
        self.calls: list[dict] = []
        self.utility_model = "utility-model"

    async def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        return self.reply


def test_service_asks_the_utility_model_greedily_with_the_schema():
    llm = _FakeLLM("[]")
    svc = PersonaService(llm)
    asyncio.run(
        svc.extract_memories_from_turn(
            db=None, user_id=None, user_text="hello", twin_text="hi"
        )
    )
    assert len(llm.calls) == 1
    call = llm.calls[0]
    assert call["model"] == "utility-model"
    assert call["temperature"] == 0.0
    assert call["json_schema"] == EXTRACTION_SCHEMA


def test_service_returns_the_parsed_memories():
    llm = _FakeLLM(
        '[{"content": "User loves pineapple pizza", "category": "preference",'
        ' "is_episodic": false, "event_date": null}]'
    )
    svc = PersonaService(llm)
    out = asyncio.run(
        svc.extract_memories_from_turn(
            db=None, user_id=None, user_text="I love pineapple pizza", twin_text="noted"
        )
    )
    assert len(out) == 1
    assert out[0]["content"] == "User loves pineapple pizza"
    assert out[0]["confidence"] == EXTRACTION_CONFIDENCE


def test_service_returns_nothing_when_the_model_returns_nothing():
    llm = _FakeLLM("[]")
    svc = PersonaService(llm)
    out = asyncio.run(
        svc.extract_memories_from_turn(
            db=None, user_id=None, user_text="hey what's up", twin_text="not much"
        )
    )
    assert out == []


def test_service_survives_a_malformed_reply():
    llm = _FakeLLM("I think the user likes pineapple pizza")
    svc = PersonaService(llm)
    out = asyncio.run(
        svc.extract_memories_from_turn(
            db=None, user_id=None, user_text="I love pineapple pizza", twin_text="noted"
        )
    )
    assert out == []


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
