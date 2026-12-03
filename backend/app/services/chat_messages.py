"""Chat-message normalisation for strict GGUF chat templates.

Why this module exists
----------------------
The local role-play model (``TheDrummer/Rocinante-X-12B-v1``) ships an
embedded chat template. It is a Mistral-style ``[INST] ... [/INST]``
template, and it is *strict*: it calls ``raise_exception()`` when the
conversation does not alternate user/assistant after an optional leading
system message.

Ollama applies that template server-side and surfaces the template error
as a 500. The chat path then dies with a message that says nothing about
the real cause -- the same failure mode this project already hit with the
Whisper/PyAV signature change.

SillyTavern and most clients paper over this by rewriting the history
before it reaches the template. We are the client, so we do the same
thing -- but in one place, with tests.

The contract, as enforced by ``sanitize_messages``
--------------------------------------------------
1. Content is coerced to ``str``. ``None`` becomes ``""`` -- a template
   that does ``message["content"] + eos`` raises a TypeError on ``None``.
2. Exactly one system message survives, and it is first. A system
   message found later is merged into the leading one, because the
   template only reads ``messages[0]`` for the system prompt.
3. Consecutive messages with the same role are merged with a blank line.
   That preserves the content and restores alternation.
4. The list starts with a user message. A leading assistant turn is
   dropped, because the template requires index 0 to be a user message.
5. The list ends with a user message. The template injects the system
   prompt into the LAST user message, so a trailing assistant turn
   would silently discard the persona.

Rule 5 is the subtle one. The template's system-prompt injection is
guarded by ``loop.last and system_message is defined``, so it only fires
when the final message is a user message. A conversation that ends on an
assistant turn loses the system prompt *without raising* -- the model
simply answers with no persona. That failure is invisible, which is
worse than a crash.

None of these rules fire on the current call sites (all of them send a
single user message, or a strictly alternating history). They are
insurance against the shapes we have not traced yet.
"""
from __future__ import annotations

from typing import Any

# Roles the strict templates understand. "tool" and friends are not used
# by this app; a message with any other role is dropped rather than
# passed through to a template that would raise on it.
_SYSTEM = "system"
_USER = "user"
_ASSISTANT = "assistant"

_KNOWN_ROLES = frozenset({_SYSTEM, _USER, _ASSISTANT})


def sanitize_messages(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Normalise a chat history so a strict chat template can render it.

    Args:
        messages: Chat messages as ``{"role": ..., "content": ...}``.
            ``content`` may be ``None`` or missing.

    Returns:
        A new list of ``{"role", "content"}`` dicts where ``content`` is
        always a string, the system prompt (if any) is first, and the
        user/assistant turns strictly alternate starting and ending on
        user. The input list is never mutated.
    """
    if not messages:
        return []

    system_parts: list[str] = []
    turns: list[tuple[str, str]] = []

    for raw in messages:
        if not isinstance(raw, dict):
            continue
        role = str(raw.get("role") or _USER)
        content = raw.get("content")
        content = "" if content is None else str(content)

        if role not in _KNOWN_ROLES:
            # Not a role this app emits. Passing it to a strict template
            # raises; dropping it keeps the rest of the conversation.
            continue

        if role == _SYSTEM:
            system_parts.append(content)
        else:
            turns.append((role, content))

    # Rule 2 -- one system message, first.
    system = "\n\n".join(p for p in system_parts if p.strip())

    # Rule 3 -- merge consecutive same-role turns.
    merged: list[tuple[str, str]] = []
    for role, content in turns:
        if merged and merged[-1][0] == role:
            merged[-1] = (role, f"{merged[-1][1]}\n\n{content}" if merged[-1][1] else content)
        else:
            merged.append((role, content))

    # Rule 4 -- must start on a user turn.
    while merged and merged[0][0] == _ASSISTANT:
        merged.pop(0)

    # Rule 5 -- must end on a user turn, or the system prompt is dropped
    # by the template without any error being raised.
    if merged and merged[-1][0] == _ASSISTANT:
        merged.append((_USER, ""))

    result: list[dict[str, str]] = []
    if system:
        result.append({"role": _SYSTEM, "content": system})
    result.extend({"role": role, "content": content} for role, content in merged)
    return result


def is_template_safe(messages: list[dict[str, Any]]) -> bool:
    """True if ``messages`` already satisfies the strict template contract.

    Used by tests and by the verification script to assert that the
    sanitiser is a no-op for the shapes the app actually sends.
    """
    return sanitize_messages(messages) == [
        {"role": str(m.get("role") or _USER), "content": "" if m.get("content") is None else str(m.get("content"))}
        for m in messages
        if isinstance(m, dict)
    ]
