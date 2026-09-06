"""Unit tests for memory consolidation parsing and validation.

These test the defensive parsing of LLM output (which is the part most
likely to break in production — LLMs are inconsistent with JSON).
The actual LLM call is mocked.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

# Set test env BEFORE importing the app
os.environ.setdefault("MINIMAX_API_KEY", "test")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("DATABASE_URL_SYNC", "postgresql+psycopg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-please-change-for-prod-32-chars")


# ----- Parsing tests -----

def test_plan_parses_valid_json():
    """The plan() method should parse clean LLM JSON output."""
    from app.services.memory_consolidation import MemoryConsolidator

    fake_response = json.dumps({
        "merges": [
            {
                "memory_ids": ["uuid1", "uuid2"],
                "merged_content": "User has a golden retriever named Max",
                "merged_category": "fact",
                "merged_confidence": 0.95,
                "reasoning": "Both about the same dog"
            }
        ],
        "duplicates": [],
        "unrelated": ["uuid3", "uuid4"]
    })

    # Mock the LLM
    mock_llm = MagicMock()
    mock_llm.chat = AsyncMock(return_value=fake_response)

    consolidator = MemoryConsolidator(llm=mock_llm)

    # Mock memories
    fake_memories = [
        MagicMock(id="uuid1", content="User has a dog", category="fact", confidence=0.8),
        MagicMock(id="uuid2", content="Dog is named Max", category="fact", confidence=0.9),
        MagicMock(id="uuid3", content="User likes pizza", category="preference", confidence=0.7),
        MagicMock(id="uuid4", content="User works in tech", category="fact", confidence=0.8),
    ]

    import asyncio
    plan = asyncio.run(consolidator.plan(fake_memories))

    assert len(plan.merges) == 1
    assert plan.merges[0]["memory_ids"] == ["uuid1", "uuid2"]
    assert plan.merges[0]["merged_content"] == "User has a golden retriever named Max"
    assert len(plan.duplicates) == 0
    assert plan.unrelated == ["uuid3", "uuid4"]


def test_plan_strips_code_fences():
    """LLMs sometimes wrap JSON in ```json ... ```. Handle that."""
    from app.services.memory_consolidation import MemoryConsolidator

    fake_response = """```json
{
  "merges": [],
  "duplicates": [],
  "unrelated": ["uuid1"]
}
```"""

    mock_llm = MagicMock()
    mock_llm.chat = AsyncMock(return_value=fake_response)
    consolidator = MemoryConsolidator(llm=mock_llm)

    import asyncio
    plan = asyncio.run(consolidator.plan([
        MagicMock(id="uuid1", content="x", category="fact", confidence=0.5)
    ]))

    assert plan.unrelated == ["uuid1"]


def test_plan_handles_invalid_json_gracefully():
    """If the LLM returns garbage, plan() should return 'unrelated for all'."""
    from app.services.memory_consolidation import MemoryConsolidator

    mock_llm = MagicMock()
    mock_llm.chat = AsyncMock(return_value="This is not JSON at all, sorry!")
    consolidator = MemoryConsolidator(llm=mock_llm)

    fake_memories = [
        MagicMock(id="uuid1", content="x", category="fact", confidence=0.5),
        MagicMock(id="uuid2", content="y", category="fact", confidence=0.5),
    ]

    import asyncio
    plan = asyncio.run(consolidator.plan(fake_memories))

    # Should fall back to "all unrelated" rather than crash
    assert len(plan.merges) == 0
    assert len(plan.duplicates) == 0
    assert set(plan.unrelated) == {"uuid1", "uuid2"}


def test_plan_handles_llm_exception():
    """If the LLM call itself fails, plan() should return safely."""
    from app.services.memory_consolidation import MemoryConsolidator

    mock_llm = MagicMock()
    mock_llm.chat = AsyncMock(side_effect=Exception("API down"))
    consolidator = MemoryConsolidator(llm=mock_llm)

    fake_memories = [
        MagicMock(id="uuid1", content="x", category="fact", confidence=0.5),
        MagicMock(id="uuid2", content="y", category="fact", confidence=0.5),
    ]

    import asyncio
    plan = asyncio.run(consolidator.plan(fake_memories))

    assert len(plan.merges) == 0
    assert set(plan.unrelated) == {"uuid1", "uuid2"}


def test_plan_short_circuits_small_batches():
    """With 0-1 memories, plan() shouldn't even call the LLM."""
    from app.services.memory_consolidation import MemoryConsolidator

    mock_llm = MagicMock()
    mock_llm.chat = AsyncMock()
    consolidator = MemoryConsolidator(llm=mock_llm)

    import asyncio
    plan = asyncio.run(consolidator.plan([]))
    assert plan.merges == []
    assert plan.duplicates == []
    assert plan.unrelated == []

    # LLM should not have been called
    mock_llm.chat.assert_not_called()


def test_format_plan_for_display_human_readable():
    """format_plan_for_display converts LLM memory_ids back to content strings."""
    from app.services.memory_consolidation import format_plan_for_display

    plan_dict = {
        "merges": [
            {
                "memory_ids": ["uuid1", "uuid2"],
                "merged_content": "Combined fact",
                "merged_category": "fact",
                "merged_confidence": 0.9,
                "reasoning": "Same topic"
            }
        ],
        "duplicates": [
            {
                "memory_ids": ["uuid3", "uuid4"],
                "keep_id": "uuid3",
                "reasoning": "Same fact"
            }
        ],
        "unrelated": ["uuid5", "uuid6"]
    }

    # Use a SimpleNamespace-like object to mock the Memory model
    from types import SimpleNamespace
    memories_by_id = {
        "uuid1": SimpleNamespace(content="User has a dog", category="fact"),
        "uuid2": SimpleNamespace(content="Dog is named Max", category="fact"),
        "uuid3": SimpleNamespace(content="User works in tech", category="fact"),
        "uuid4": SimpleNamespace(content="User is in tech industry", category="fact"),
    }

    # format_plan_for_display expects a ConsolidationPlan, not a dict. Build one.
    from app.services.memory_consolidation import ConsolidationPlan
    plan = ConsolidationPlan(
        merges=plan_dict["merges"],
        duplicates=plan_dict["duplicates"],
        unrelated=plan_dict["unrelated"],
    )

    display = format_plan_for_display(plan, memories_by_id)

    assert len(display["merges"]) == 1
    assert display["merges"][0]["source_contents"] == ["User has a dog", "Dog is named Max"]
    assert display["merges"][0]["merged_content"] == "Combined fact"
    assert display["duplicates"][0]["source_contents"] == [
        "User works in tech", "User is in tech industry"
    ]
    assert display["unrelated_count"] == 2
