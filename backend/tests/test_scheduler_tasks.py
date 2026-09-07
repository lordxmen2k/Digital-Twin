"""Unit tests for scheduler_tasks (v4.2.0).

3 tests covering the proactive flow scheduler:
- select_due_flows: pure function returning due flows
- apply_send: state transition with tone check
- Constants: POLL_INTERVAL_S, DUE_WINDOW_S
"""
from __future__ import annotations

import unittest
import uuid
from datetime import datetime, timedelta, timezone

from app.services.proactive_flow import FlowState
from app.services.scheduler_tasks import (
    POLL_INTERVAL_S,
    DUE_WINDOW_S,
    select_due_flows,
    apply_send,
)


class SchedulerConstants(unittest.TestCase):
    def test_poll_interval_60s(self):
        self.assertEqual(POLL_INTERVAL_S, 60)

    def test_due_window_90s(self):
        self.assertEqual(DUE_WINDOW_S, 90)


class SelectDueFlows(unittest.TestCase):
    def _flow(self, state, next_at_offset_s, messages_sent=0):
        now = datetime.now(timezone.utc)
        return FlowState(
            state=state,
            messages_sent=messages_sent,
            paused=False,
            last_user_message_at=None,
            next_action_at=now + timedelta(seconds=next_at_offset_s),
            created_at=now,
            finished_at=None,
        )

    def test_no_flows(self):
        self.assertEqual(select_due_flows([], {}), [])

    def test_asked_due_now(self):
        f = self._flow("asked", next_at_offset_s=0)
        # flow_id is None on the FlowState, so it gets filtered out
        due = select_due_flows([f], {})
        self.assertEqual(len(due), 0)

    def test_asked_due_with_match(self):
        flow_id = uuid.uuid4()
        f = self._flow("asked", next_at_offset_s=0)
        f.flow_id = flow_id
        due = select_due_flows(
            [f],
            {flow_id: {"trigger": "user_mentioned_event", "next_message_text": "Hey!"}},
        )
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0].state, "asked")

    def test_terminal_not_due(self):
        f = self._flow("done", next_at_offset_s=0, messages_sent=3)
        due = select_due_flows([f], {})
        self.assertEqual(len(due), 0)

    def test_pending_not_due(self):
        f = self._flow("pending", next_at_offset_s=0)
        due = select_due_flows([f], {})
        self.assertEqual(len(due), 0)

    def test_far_future_not_due(self):
        f = self._flow("asked", next_at_offset_s=3600)
        due = select_due_flows([f], {})
        self.assertEqual(len(due), 0)


class ApplySend(unittest.TestCase):
    def _flow(self, state, messages_sent=0):
        now = datetime.now(timezone.utc)
        return FlowState(
            state=state,
            messages_sent=messages_sent,
            paused=False,
            last_user_message_at=None,
            next_action_at=None,
            created_at=now,
            finished_at=None,
        )

    def test_send_asked_to_asked_again(self):
        f = self._flow("asked", messages_sent=0)
        nxt = apply_send(f, "Hey, the wedding is in 3 days!")
        self.assertEqual(nxt.state, "asked_again")
        self.assertEqual(nxt.messages_sent, 1)

    def test_send_with_nagging_tone_no_change(self):
        f = self._flow("asked", messages_sent=0)
        nxt = apply_send(f, "Don't forget the wedding!")
        # Tone check should reject; state unchanged
        self.assertEqual(nxt.state, "asked")
        self.assertEqual(nxt.messages_sent, 0)

    def test_at_max_messages_no_send(self):
        f = self._flow("asked", messages_sent=3)
        nxt = apply_send(f, "Hey, the wedding is in 3 days!")
        self.assertEqual(nxt.state, "asked")
        self.assertEqual(nxt.messages_sent, 3)

    def test_asked_again_send_advances_to_expired(self):
        f = self._flow("asked_again", messages_sent=1)
        nxt = apply_send(f, "Hey, just checking in.")
        self.assertEqual(nxt.state, "expired")
        self.assertIsNotNone(nxt.finished_at)

    def test_terminal_state_no_change(self):
        f = self._flow("done", messages_sent=3)
        nxt = apply_send(f, "Hey there!")
        self.assertEqual(nxt.state, "done")
        self.assertEqual(nxt.messages_sent, 3)


if __name__ == "__main__":
    unittest.main()
