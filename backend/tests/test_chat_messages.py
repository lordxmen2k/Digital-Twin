"""Tests for the strict-chat-template message sanitiser.

The local role-play model (Rocinante-X-12B) ships a chat template that
raises an exception unless the conversation alternates user/assistant
after an optional leading system message, and that silently DROPS the
system prompt if the conversation ends on an assistant turn.

Both of those are tested here, because the second one fails without an
error and that is the dangerous kind of failure.
"""
from __future__ import annotations

from app.services.chat_messages import is_template_safe, sanitize_messages


class TestNoOpOnConformingInput:
    """The shapes the app actually sends must pass through untouched."""

    def test_single_user_message_is_unchanged(self):
        messages = [{"role": "user", "content": "hello"}]
        assert sanitize_messages(messages) == messages

    def test_system_plus_user_is_unchanged(self):
        messages = [
            {"role": "system", "content": "You are Spider-Man."},
            {"role": "user", "content": "hello"},
        ]
        assert sanitize_messages(messages) == messages

    def test_alternating_history_is_unchanged(self):
        messages = [
            {"role": "system", "content": "You are Spider-Man."},
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "Hey, what's up?"},
            {"role": "user", "content": "not much"},
        ]
        assert sanitize_messages(messages) == messages

    def test_the_real_chat_path_shape_is_unchanged(self):
        """What twin.py builds: [system, user, assistant, user...]."""
        messages = [{"role": "system", "content": "persona"}]
        for i in range(3):
            messages.append({"role": "user", "content": f"q{i}"})
            messages.append({"role": "assistant", "content": f"a{i}"})
        messages.append({"role": "user", "content": "final"})
        assert sanitize_messages(messages) == messages

    def test_input_list_is_not_mutated(self):
        messages = [{"role": "user", "content": "hi"}]
        sanitize_messages(messages)
        assert messages == [{"role": "user", "content": "hi"}]

    def test_empty_list_stays_empty(self):
        assert sanitize_messages([]) == []


class TestContentCoercion:
    def test_none_content_becomes_empty_string(self):
        """A template doing message["content"] + eos raises on None."""
        out = sanitize_messages([{"role": "user", "content": None}])
        assert out == [{"role": "user", "content": ""}]
        assert isinstance(out[0]["content"], str)

    def test_missing_content_key_becomes_empty_string(self):
        out = sanitize_messages([{"role": "user"}])
        assert out == [{"role": "user", "content": ""}]

    def test_non_string_content_is_stringified(self):
        out = sanitize_messages([{"role": "user", "content": 42}])
        assert out == [{"role": "user", "content": "42"}]

    def test_none_content_does_not_break_alternation(self):
        out = sanitize_messages(
            [
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": None},
                {"role": "user", "content": "again"},
            ]
        )
        assert [m["role"] for m in out] == ["user", "assistant", "user"]


class TestSystemPromptHandling:
    def test_system_message_later_in_the_list_is_hoisted_to_front(self):
        out = sanitize_messages(
            [
                {"role": "user", "content": "hi"},
                {"role": "system", "content": "You are Batman."},
                {"role": "assistant", "content": "..."},
            ]
        )
        assert out[0]["role"] == "system"
        assert out[0]["content"] == "You are Batman."

    def test_multiple_system_messages_are_merged(self):
        out = sanitize_messages(
            [
                {"role": "system", "content": "First."},
                {"role": "user", "content": "hi"},
                {"role": "system", "content": "Second."},
            ]
        )
        systems = [m for m in out if m["role"] == "system"]
        assert len(systems) == 1
        assert "First." in systems[0]["content"]
        assert "Second." in systems[0]["content"]

    def test_empty_system_message_is_not_emitted(self):
        out = sanitize_messages(
            [
                {"role": "system", "content": "   "},
                {"role": "user", "content": "hi"},
            ]
        )
        assert [m["role"] for m in out] == ["user"]

    def test_system_only_message_survives(self):
        out = sanitize_messages([{"role": "system", "content": "persona"}])
        assert out == [{"role": "system", "content": "persona"}]


class TestAlternation:
    def test_consecutive_user_messages_are_merged(self):
        out = sanitize_messages(
            [
                {"role": "user", "content": "one"},
                {"role": "user", "content": "two"},
            ]
        )
        assert len(out) == 1
        assert "one" in out[0]["content"]
        assert "two" in out[0]["content"]

    def test_consecutive_assistant_messages_are_merged(self):
        out = sanitize_messages(
            [
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "a"},
                {"role": "assistant", "content": "b"},
                {"role": "user", "content": "again"},
            ]
        )
        assert [m["role"] for m in out] == ["user", "assistant", "user"]
        assert "a" in out[1]["content"]
        assert "b" in out[1]["content"]

    def test_leading_assistant_message_is_dropped(self):
        out = sanitize_messages(
            [
                {"role": "assistant", "content": "..."},
                {"role": "user", "content": "hi"},
            ]
        )
        assert [m["role"] for m in out] == ["user"]

    def test_trailing_assistant_gets_an_empty_user_turn(self):
        """Otherwise the template drops the system prompt silently."""
        out = sanitize_messages(
            [
                {"role": "system", "content": "persona"},
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "reply"},
            ]
        )
        assert [m["role"] for m in out] == ["system", "user", "assistant", "user"]
        assert out[-1]["content"] == ""

    def test_merged_output_always_alternates(self):
        out = sanitize_messages(
            [
                {"role": "system", "content": "p"},
                {"role": "assistant", "content": "x"},
                {"role": "user", "content": "a"},
                {"role": "user", "content": "b"},
                {"role": "assistant", "content": "c"},
            ]
        )
        roles = [m["role"] for m in out if m["role"] != "system"]
        # The leading assistant is dropped, the two user turns merge, and
        # the trailing assistant gets an empty user turn so the template
        # still receives the system prompt.
        assert roles == ["user", "assistant", "user"]

    def test_output_invariant_holds_for_any_input(self):
        """Starts on user, ends on user, alternates strictly."""
        cases = [
            [],
            [{"role": "system", "content": "p"}],
            [{"role": "user", "content": "a"}],
            [{"role": "assistant", "content": "a"}],
            [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}],
            [{"role": "assistant", "content": "a"}, {"role": "user", "content": "b"}],
            [
                {"role": "user", "content": "a"},
                {"role": "user", "content": "b"},
                {"role": "assistant", "content": "c"},
                {"role": "user", "content": "d"},
            ],
            [
                {"role": "system", "content": "p"},
                {"role": "assistant", "content": "x"},
                {"role": "user", "content": "a"},
            ],
        ]
        for case in cases:
            out = sanitize_messages(case)
            roles = [m["role"] for m in out if m["role"] != "system"]
            if not roles:
                continue
            assert roles[0] == "user", case
            assert roles[-1] == "user", case
            for a, b in zip(roles, roles[1:]):
                assert a != b, case
            assert out[0]["role"] in ("system", "user"), case


class TestUnknownRoles:
    def test_tool_message_is_dropped_rather_than_crashing(self):
        out = sanitize_messages(
            [
                {"role": "user", "content": "hi"},
                {"role": "tool", "content": "result"},
                {"role": "assistant", "content": "ok"},
                {"role": "user", "content": "more"},
            ]
        )
        assert [m["role"] for m in out] == ["user", "assistant", "user"]

    def test_non_dict_entries_are_skipped(self):
        out = sanitize_messages(["nonsense", {"role": "user", "content": "hi"}])
        assert out == [{"role": "user", "content": "hi"}]


class TestTemplateSafePredicate:
    def test_conforming_history_is_reported_safe(self):
        assert is_template_safe(
            [
                {"role": "system", "content": "p"},
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "hey"},
                {"role": "user", "content": "more"},
            ]
        )

    def test_non_conforming_history_is_reported_unsafe(self):
        assert not is_template_safe(
            [
                {"role": "user", "content": "hi"},
                {"role": "user", "content": "again"},
            ]
        )
