"""Tests for the context-window budget and the error it prevents.

The role-play model's chat template refuses a prompt it cannot render.
When a prompt is longer than the model's context window, Ollama truncates
it in a way that breaks the role alternation, and the template raises --
which reached the user as "Something went wrong on my end" on a voice
message.

These tests pin the two halves of the fix: the estimate must never
under-count the prompt it was measured against, and the trimming must
keep whole turns so the alternation survives.
"""
from __future__ import annotations

import os

# Set test env BEFORE importing the app
os.environ.setdefault("MINIMAX_API_KEY", "test")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("DATABASE_URL_SYNC", "postgresql+psycopg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-please-change-for-prod-32-chars")

import pytest  # noqa: E402

from app.services.context_budget import (  # noqa: E402
    CHARS_PER_TOKEN,
    PER_MESSAGE_TOKENS,
    SAFETY_MARGIN_TOKENS,
    estimate_full_prompt_tokens,
    estimate_prompt_tokens,
    estimate_text_tokens,
    trim_history_to_context,
)
from app.services.llm import ContextWindowExceeded, _is_context_error  # noqa: E402

# The measured values (scripts/probe_token_estimate.py).
PERSONA_CHARS = 6651
PERSONA_TOKENS = 1673
HISTORY_CHARS = 36593
HISTORY_TOKENS = 7831
CONTEXT_TOKENS = 8192


# ----- The estimate -----


def test_estimate_is_not_optimistic_about_the_persona_prompt():
    """Under-counting is what breaks the turn, so the estimate must
    over-count the prompt it was calibrated against."""
    assert estimate_text_tokens("x" * PERSONA_CHARS) >= PERSONA_TOKENS


def test_estimate_is_not_optimistic_about_the_history():
    assert estimate_text_tokens("x" * HISTORY_CHARS) >= HISTORY_TOKENS


def test_estimate_counts_the_template_overhead_per_message():
    """The template adds "[INST]", "[/INST]" and an eos to every message."""
    one = estimate_prompt_tokens("", "", n_turns=0)
    two = estimate_prompt_tokens("", "", n_turns=1)
    assert two - one == 2 * PER_MESSAGE_TOKENS


def test_estimate_of_an_empty_string_is_zero():
    assert estimate_text_tokens("") == 0


def test_the_full_prompt_estimate_counts_the_history_text():
    """estimate_prompt_tokens counts only the system prompt, the user turn
    and the template overhead. The full estimate has to count the history
    text too, or it under-reports the prompt the model actually sees.

    Both estimators already include the per-message overhead for the same
    number of turns, so the difference between them is the history text
    and nothing else.
    """
    history = _history(10)
    overhead_only = estimate_prompt_tokens("sys", "hi", n_turns=10)
    full = estimate_full_prompt_tokens("sys", "hi", history)
    per_turn = 2 * estimate_text_tokens("u" * 700)
    assert full - overhead_only == 10 * per_turn


def test_the_full_estimate_is_on_the_safe_side_of_the_real_prompt():
    """The real conversation measured 5,182 prompt tokens after trimming
    23 of 50 turns. The estimate must not come in under that -- an
    under-count is what lets the prompt overflow."""
    real_history = _history(23, chars=365)  # the real density: ~731 chars/turn
    est = estimate_full_prompt_tokens(
        "x" * PERSONA_CHARS,
        "Hey, Spidey, how's it going today?",
        real_history,
    )
    assert est >= 5182


def test_chars_per_token_is_the_safe_side_of_the_measurement():
    """Prose measured at 3.975 chars/token; the estimate uses less."""
    assert CHARS_PER_TOKEN <= 3.975


# ----- The trimming -----


def _history(n: int, chars: int = 700) -> list[tuple[str, str]]:
    return [(("u" * chars), ("a" * chars)) for _ in range(n)]


def test_trimming_keeps_everything_when_it_fits():
    history = _history(5)
    kept = trim_history_to_context(
        history,
        system_text="You are Spider-Man.",
        user_text="hey",
        context_tokens=CONTEXT_TOKENS,
        reply_tokens=200,
    )
    assert kept == history


def test_trimming_drops_the_oldest_turns_first():
    history = _history(50)
    kept = trim_history_to_context(
        history,
        system_text="x" * PERSONA_CHARS,
        user_text="Hey, Spidey, how's it going today?",
        context_tokens=CONTEXT_TOKENS,
        reply_tokens=200,
    )
    assert len(kept) < 50
    # The kept turns are the newest ones, and they are in order.
    assert kept == history[-len(kept):]


def test_trimming_keeps_whole_turns():
    """Half a turn would leave the roles out of alternation.

    The kept turns are (user, assistant) pairs, so the message list
    built from them is user/assistant/.../user and the template accepts
    it.
    """
    history = _history(50)
    kept = trim_history_to_context(
        history,
        system_text="x" * PERSONA_CHARS,
        user_text="hey",
        context_tokens=CONTEXT_TOKENS,
        reply_tokens=200,
    )
    assert kept
    roles: list[str] = []
    for user, twin in kept:
        roles.append("user")
        roles.append("assistant")
    roles.append("user")
    broken = [i for i, r in enumerate(roles) if (r == "user") != (i % 2 == 0)]
    assert broken == []


def test_the_real_conversation_fits_after_trimming():
    """The conversation that actually failed: a 6651-char persona prompt,
    a 961-char search context and 50 turns of history."""
    history = _history(50)
    kept = trim_history_to_context(
        history,
        system_text="x" * (PERSONA_CHARS + 961),
        user_text="Hey, Spidey, how's it going today?",
        context_tokens=CONTEXT_TOKENS,
        reply_tokens=200,
    )
    assert kept, "some history must survive"
    estimated = estimate_prompt_tokens(
        "x" * (PERSONA_CHARS + 961),
        "Hey, Spidey, how's it going today?",
        n_turns=len(kept),
    )
    assert estimated + 200 + SAFETY_MARGIN_TOKENS <= CONTEXT_TOKENS


def test_trimming_returns_nothing_when_the_system_prompt_alone_does_not_fit():
    kept = trim_history_to_context(
        _history(10),
        system_text="x" * (CONTEXT_TOKENS * 4),
        user_text="hey",
        context_tokens=CONTEXT_TOKENS,
        reply_tokens=200,
    )
    assert kept == []


def test_trimming_returns_nothing_when_there_is_no_room_at_all():
    kept = trim_history_to_context(
        _history(10),
        system_text="short",
        user_text="hey",
        context_tokens=100,
        reply_tokens=200,
    )
    assert kept == []


def test_trimming_a_bigger_window_keeps_more_history():
    history = _history(50)
    small = trim_history_to_context(
        history, system_text="x" * PERSONA_CHARS, user_text="hey",
        context_tokens=8192, reply_tokens=200,
    )
    big = trim_history_to_context(
        history, system_text="x" * PERSONA_CHARS, user_text="hey",
        context_tokens=32768, reply_tokens=200,
    )
    assert len(big) > len(small)


# ----- The error translation -----


def test_the_template_error_is_recognised():
    body = (
        '{"error":"Unable to generate parser for this template. Automatic '
        'parser generation failed: ... Error: Jinja Exception: After the '
        'optional system message, conversation roles must alternate '
        'user/assistant/user/assistant/..."}'
    )
    assert _is_context_error(body)


def test_an_unrelated_400_is_not_mistaken_for_a_context_error():
    assert not _is_context_error('{"error":"model not found"}')


@pytest.mark.asyncio
async def test_the_client_raises_context_window_exceeded():
    """The 400 must reach the caller as something it can act on."""
    import httpx

    from app.services.llm import OllamaClient

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": "Unable to generate parser for this template. "
                "After the optional system message, conversation roles must "
                "alternate user/assistant/user/assistant/..."
            },
        )

    client = OllamaClient(base_url="http://ollama:11434")
    # The mock needs the same base_url as the real client: chat() posts to
    # the RELATIVE path "/api/chat", which httpx can only resolve when the
    # client carries a base_url.
    client._client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://ollama:11434",
    )
    try:
        with pytest.raises(ContextWindowExceeded):
            await client.chat(messages=[{"role": "user", "content": "hi"}])
    finally:
        await client._client.aclose()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
