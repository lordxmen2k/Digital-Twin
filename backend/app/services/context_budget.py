"""Fitting a prompt to the model's context window.

Why this exists
---------------
The role-play model's chat template refuses a history it cannot render.
It raises when the roles do not alternate, and Ollama's truncation of an
over-long prompt drops an odd number of leading messages -- so a prompt
that is too long does not come back as a clean "context exceeded", it
comes back as HTTP 400 "Unable to generate parser for this template",
and the user gets "Something went wrong on my end".

Measured (scripts/probe_token_estimate.py, scripts/probe_chat_template3.py):

    persona prompt, 6651 chars          -> 1673 tokens
    50-turn history, 36593 chars        -> 7831 tokens
    one turn, 512 chars, 2 messages     ->  141 tokens

so the density is about 4 characters per token for prose, and the
template adds about 6 tokens per message for its "[INST]" / "[/INST]" /
eos markers.

The density depends on the text: prose tokenises at ~4 chars/token,
repetitive short exchanges at ~5. The estimate below uses the DENSER of
the two, so it over-counts rather than under-counts -- over-counting
costs a few turns of history, under-counting costs the whole turn.

The window itself is not hard-coded here. It is read from Ollama's own
metadata (`OllamaClient.context_length`), so it always matches the model
that is actually loaded.
"""
from __future__ import annotations

from typing import Sequence

# Characters per token used for the estimate. Deliberately lower than the
# measured 3.975 for prose, so the estimate is on the safe side.
CHARS_PER_TOKEN = 3.5

# What the chat template adds per message: "[INST]", "[/INST]" and the
# end-of-turn token.
PER_MESSAGE_TOKENS = 6

# Headroom for the reply itself, the template's markers and any drift
# between the estimate and the real tokeniser.
SAFETY_MARGIN_TOKENS = 512


def estimate_text_tokens(text: str) -> int:
    """Estimate the tokens in a piece of text."""
    if not text:
        return 0
    return int(len(text) / CHARS_PER_TOKEN) + 1


def estimate_prompt_tokens(
    system_text: str,
    user_text: str,
    n_turns: int,
    chars_per_token: float = CHARS_PER_TOKEN,
    per_message_tokens: int = PER_MESSAGE_TOKENS,
) -> int:
    """Estimate the tokens in a chat prompt with ``n_turns`` history turns.

    This counts the system prompt, the current user turn and the
    template's per-message overhead. It does NOT count the history text --
    use :func:`estimate_full_prompt_tokens` for a whole prompt.
    """
    text_tokens = estimate_text_tokens(system_text) + estimate_text_tokens(user_text)
    # One message for the system prompt, one for the current user turn,
    # and two for every history turn.
    message_tokens = (2 + 2 * n_turns) * per_message_tokens
    if chars_per_token != CHARS_PER_TOKEN:
        text_tokens = int((len(system_text) + len(user_text)) / chars_per_token)
    return text_tokens + message_tokens


def estimate_full_prompt_tokens(
    system_text: str,
    user_text: str,
    history: Sequence[tuple[str, str]],
    chars_per_token: float = CHARS_PER_TOKEN,
    per_message_tokens: int = PER_MESSAGE_TOKENS,
) -> int:
    """Estimate the tokens in the WHOLE prompt, history text included.

    The number the model actually sees is the prompt plus the template's
    markers. On the real conversation this estimate came out at ~7,000
    tokens against a measured 5,182 -- over-counting by design.
    """
    text_tokens = estimate_text_tokens(system_text) + estimate_text_tokens(user_text)
    for user, twin in history:
        text_tokens += estimate_text_tokens(user) + estimate_text_tokens(twin)
    message_tokens = (2 + 2 * len(history)) * per_message_tokens
    if chars_per_token != CHARS_PER_TOKEN:
        chars = len(system_text) + len(user_text)
        chars += sum(len(u) + len(a) for u, a in history)
        text_tokens = int(chars / chars_per_token)
    return text_tokens + message_tokens


def trim_history_to_context(
    history: Sequence[tuple[str, str]],
    system_text: str,
    user_text: str,
    context_tokens: int,
    reply_tokens: int,
    chars_per_token: float = CHARS_PER_TOKEN,
    per_message_tokens: int = PER_MESSAGE_TOKENS,
    margin_tokens: int = SAFETY_MARGIN_TOKENS,
) -> list[tuple[str, str]]:
    """Drop the oldest turns until the prompt fits the context window.

    Args:
        history: (user_text, twin_text) pairs, OLDEST FIRST.
        system_text: the system prompt, which is sent with every request.
        user_text: the current user turn.
        context_tokens: the model's context window.
        reply_tokens: room to leave for the reply.
        chars_per_token: characters per token, for the estimate.
        per_message_tokens: the template's per-message overhead.
        margin_tokens: extra headroom.

    Returns:
        The kept turns, oldest first. The alternation the template insists
        on is preserved: turns are dropped in whole pairs, never one side
        of a turn.
    """
    budget = context_tokens - reply_tokens - margin_tokens
    if budget <= 0:
        return []

    def text_tokens(text: str) -> int:
        if not text:
            return 0
        return int(len(text) / chars_per_token) + 1

    used = text_tokens(system_text) + text_tokens(user_text)
    # The system message and the current user turn are two more messages.
    used += 2 * per_message_tokens
    if used > budget:
        # Even with no history at all the prompt does not fit. The caller
        # has to decide what to do about that.
        return []

    kept: list[tuple[str, str]] = []
    for user, twin in reversed(history):
        cost = text_tokens(user) + text_tokens(twin) + 2 * per_message_tokens
        if used + cost > budget:
            break
        used += cost
        kept.append((user, twin))

    kept.reverse()
    return kept
