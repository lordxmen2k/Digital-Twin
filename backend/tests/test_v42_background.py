"""Unit tests for v42_background (v4.2.0).

2 tests covering the unified weekly envelope + proposal-spawn decision.
"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from app.services.v42_background import (
    ProactiveFlowCandidate,
    is_candidate_valid,
    should_spawn_proposal_this_week,
    uses_weekly_ping_envelope,
    WEEKLY_PING_ENVELOPE_TYPES,
    WEEKLY_PING_LIMIT,
)


class WeeklyPingEnvelope(unittest.TestCase):
    def test_proactive_flow_uses_envelope(self):
        self.assertTrue(uses_weekly_ping_envelope("proactive_flow_message"))

    def test_skill_proposal_uses_envelope(self):
        self.assertTrue(uses_weekly_ping_envelope("skill_proposal_spawn"))

    def test_unrelated_message_doesnt(self):
        self.assertFalse(uses_weekly_ping_envelope("daily_video"))

    def test_weekly_limit_is_1(self):
        # v3.8.0 hard rule: 1 ping per week. Shared with v4.2.0.
        self.assertEqual(WEEKLY_PING_LIMIT, 1)

    def test_envelope_has_5_v42_reasons(self):
        # The 5 v4.2.0 ProactiveFlow reasons that go through this
        # envelope (plus proactive_flow_message + skill_proposal_spawn)
        self.assertIn("user_mentioned_event", WEEKLY_PING_ENVELOPE_TYPES)
        self.assertIn("user_asked_unanswered", WEEKLY_PING_ENVELOPE_TYPES)
        self.assertIn("task_awaiting_user", WEEKLY_PING_ENVELOPE_TYPES)
        self.assertIn("user_inactive_too_long", WEEKLY_PING_ENVELOPE_TYPES)
        self.assertIn("skill_proposal_pending", WEEKLY_PING_ENVELOPE_TYPES)


class CandidateValidation(unittest.TestCase):
    def test_good_trigger_valid(self):
        c = ProactiveFlowCandidate(
            trigger="user_mentioned_event",
            payload={"event_name": "Wedding", "event_date": "2026-10-15"},
            reason="user mentioned a wedding",
        )
        self.assertTrue(is_candidate_valid(c))

    def test_bad_trigger_invalid(self):
        c = ProactiveFlowCandidate(
            trigger="re_engagement",
            payload={},
            reason="manufactured urgency",
        )
        self.assertFalse(is_candidate_valid(c))

    def test_unknown_trigger_invalid(self):
        c = ProactiveFlowCandidate(
            trigger="made-up-reason",
            payload={},
            reason="unknown",
        )
        self.assertFalse(is_candidate_valid(c))


class ProposalSpawning(unittest.TestCase):
    def test_under_threshold_no(self):
        now = datetime.now(timezone.utc)
        sigs = [now - timedelta(days=10)]
        self.assertFalse(should_spawn_proposal_this_week(sigs, proposals_this_month=0))

    def test_at_threshold_yes(self):
        now = datetime.now(timezone.utc)
        sigs = [now, now, now]
        self.assertTrue(should_spawn_proposal_this_week(sigs, proposals_this_month=0))

    def test_at_cap_no(self):
        now = datetime.now(timezone.utc)
        sigs = [now, now, now]
        self.assertFalse(should_spawn_proposal_this_week(sigs, proposals_this_month=3))

    def test_4_signals_still_yes(self):
        now = datetime.now(timezone.utc)
        sigs = [now, now, now, now]
        self.assertTrue(should_spawn_proposal_this_week(sigs, proposals_this_month=1))


if __name__ == "__main__":
    unittest.main()
