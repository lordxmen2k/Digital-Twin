"""Integration tests for skill_evaluator + scheduler_tasks + v42_background.

2 tests covering the end-to-end proposal generation pipeline:
- gap signals accumulate, threshold triggers a proposal
- proposal respects the 3-per-month cap
"""
from __future__ import annotations

import unittest
import uuid
from datetime import datetime, timedelta, timezone

from app.services.skill_evaluator import (
    decide_gap_signal,
    should_generate_proposal,
)
from app.services.proactive_flow import (
    FlowState,
    build_wedding_initial_message,
    passes_tone_check,
)
from app.services.scheduler_tasks import select_due_flows, apply_send
from app.services.v42_background import (
    ProactiveFlowCandidate,
    is_candidate_valid,
    should_spawn_proposal_this_week,
)


class EndToEndProposalPipeline(unittest.TestCase):
    """Simulate the full pipeline:
    1. User asks "can you design a logo for my bakery?" 3 times
    2. Each time the gap signal is recorded
    3. After 3rd time, the weekly check sees the threshold met
    4. should_spawn_proposal_this_week returns True
    """

    def test_three_gap_signals_trigger_proposal(self):
        now = datetime.now(timezone.utc)
        # 1. Three user requests, all "logo design"
        user_messages = [
            "Can you help me design a logo for my bakery?",
            "I need a logo design for the bakery — different style",
            "What if we tried another logo design for the bakery?",
        ]
        # 2. Each time the gap signal is recorded
        for msg in user_messages:
            d = decide_gap_signal(msg, matched_skill_id=None)
            self.assertTrue(
                d.should_record_gap_signal,
                f"expected gap signal for {msg!r}, got: {d}",
            )
        # 3. Three gap signals in 30 days
        gap_signals = [now, now - timedelta(days=10), now - timedelta(days=20)]
        # 4. should_spawn_proposal_this_week
        self.assertTrue(
            should_spawn_proposal_this_week(gap_signals, proposals_this_month=0),
        )

    def test_proposal_cap_blocks_4th(self):
        now = datetime.now(timezone.utc)
        # User has 3 proposals this month already
        gap_signals = [now, now, now, now]  # 4 signals
        # But the cap is 3 per month
        self.assertFalse(
            should_spawn_proposal_this_week(gap_signals, proposals_this_month=3),
        )


class EndToEndWeddingFlow(unittest.TestCase):
    """The wedding reminder: user mentions event -> flow starts ->
    ProactiveFlowScheduler picks it up -> apply_send with a good
    message -> state advances to asked_again.

    For v4.2.0 we test the pure logic. The DB wiring is in
    scheduler_tasks.py and the chat orchestrator.
    """

    def test_full_wedding_flow_lifecycle(self):
        # 1. User mentions a wedding
        # (In production: the LLM detects "wedding" + future date
        #  and the chat orchestrator starts a ProactiveFlow.)
        candidate = ProactiveFlowCandidate(
            trigger="user_mentioned_event",
            payload={"event_name": "Mark's wedding", "event_date": "2026-10-15"},
            reason="user mentioned a wedding",
        )
        self.assertTrue(is_candidate_valid(candidate))

        # 2. Build the initial message
        msg = build_wedding_initial_message("Mark's wedding", "2026-10-15")
        self.assertTrue(passes_tone_check(msg))

        # 3. State starts as pending, advances to asked after initial send
        from app.services.proactive_flow import advance_state
        new_state = advance_state("pending", "send_initial")
        self.assertEqual(new_state, "asked")

        # 4. 24h later, scheduler picks up + apply_send
        now = datetime.now(timezone.utc)
        f = FlowState(
            state="asked", messages_sent=0, paused=False,
            last_user_message_at=None,
            next_action_at=now + timedelta(seconds=24 * 3600),
            created_at=now, finished_at=None,
        )
        # 5. apply_send with a clean message
        reminder = "Hey, the wedding is in 3 days! Do you have your outfit ready?"
        self.assertTrue(passes_tone_check(reminder))
        nxt = apply_send(f, reminder)
        self.assertEqual(nxt.state, "asked_again")
        self.assertEqual(nxt.messages_sent, 1)

    def test_wedding_flow_blocks_nagging_message(self):
        # Tone check rejects "Don't forget!"
        from app.services.proactive_flow import advance_state
        bad = "Don't forget the wedding! Get your gift now!"
        self.assertFalse(passes_tone_check(bad))


if __name__ == "__main__":
    unittest.main()
