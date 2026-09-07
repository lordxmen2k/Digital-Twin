"""Unit tests for skill_evaluator (v4.2.0).

5 tests covering the 5 hard rules + the per-turn evaluation logic.
"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from app.services.skill_evaluator import (
    GAP_SIGNAL_THRESHOLD,
    GAP_SIGNAL_WINDOW_DAYS,
    PROPOSAL_MAX_PER_USER_PER_MONTH,
    EVALUATOR_OVERHEAD_MS,
    is_explicit_negative_feedback,
    is_explicit_positive_feedback,
    is_2turn_reask,
    decide_gap_signal,
    should_generate_proposal,
    should_propose_skill_update,
    evaluate_turn,
)


class EvaluatorConstants(unittest.TestCase):
    def test_hard_rule_threshold(self):
        self.assertEqual(GAP_SIGNAL_THRESHOLD, 3)

    def test_hard_rule_window(self):
        self.assertEqual(GAP_SIGNAL_WINDOW_DAYS, 30)

    def test_hard_rule_max_proposals(self):
        self.assertEqual(PROPOSAL_MAX_PER_USER_PER_MONTH, 3)

    def test_hard_rule_overhead(self):
        self.assertLess(EVALUATOR_OVERHEAD_MS, 100)  # target <50ms, hard cap <100ms


class ExplicitFeedbackDetection(unittest.TestCase):
    def test_thumbs_down(self):
        self.assertTrue(is_explicit_negative_feedback("not helpful, 👎"))

    def test_this_is_wrong(self):
        self.assertTrue(is_explicit_negative_feedback("This is wrong."))

    def test_thanks_positive(self):
        self.assertTrue(is_explicit_positive_feedback("Thanks!"))

    def test_thumbs_up(self):
        self.assertTrue(is_explicit_positive_feedback("👍 great"))

    def test_neutral_message_neither(self):
        self.assertFalse(is_explicit_negative_feedback("What time is it?"))
        self.assertFalse(is_explicit_positive_feedback("What time is it?"))


class TwoTurnReask(unittest.TestCase):
    def test_similar_message_reask(self):
        self.assertTrue(is_2turn_reask(
            "What time does the store open?",
            "When does the store open?",
        ))

    def test_dissimilar_message_no_reask(self):
        self.assertFalse(is_2turn_reask(
            "What time is the meeting?",
            "Tell me a joke about cats.",
        ))

    def test_no_previous_message(self):
        self.assertFalse(is_2turn_reask("Hi there!", None))


class GapSignalDetection(unittest.TestCase):
    def test_no_skill_match_records_signal(self):
        d = decide_gap_signal(
            "Can you help me design a logo for my bakery?",
            matched_skill_id=None,
        )
        self.assertTrue(d.should_record_gap_signal)
        self.assertTrue(len(d.proposed_topic) > 0)

    def test_skill_match_no_signal(self):
        d = decide_gap_signal(
            "What time is it?",
            matched_skill_id="morning-brief",
        )
        self.assertFalse(d.should_record_gap_signal)

    def test_short_message_no_signal(self):
        d = decide_gap_signal("hi", matched_skill_id=None)
        self.assertFalse(d.should_record_gap_signal)

    def test_no_request_verb_no_signal(self):
        d = decide_gap_signal(
            "Yesterday I went to the store and bought some milk and bread",
            matched_skill_id=None,
        )
        self.assertFalse(d.should_record_gap_signal)

    def test_topic_slug_derived(self):
        d = decide_gap_signal(
            "Can you help me design a logo for my bakery?",
            matched_skill_id=None,
        )
        self.assertIn("logo", d.proposed_topic)


class ProposalThreshold(unittest.TestCase):
    def test_3_signals_under_30d_yes(self):
        now = datetime.now(timezone.utc)
        sigs = [
            now - timedelta(days=20),
            now - timedelta(days=10),
            now - timedelta(days=2),
        ]
        self.assertTrue(should_generate_proposal(sigs, proposals_this_month=0))

    def test_2_signals_no(self):
        now = datetime.now(timezone.utc)
        sigs = [now - timedelta(days=10), now - timedelta(days=2)]
        self.assertFalse(should_generate_proposal(sigs, proposals_this_month=0))

    def test_3_signals_older_than_30d_no(self):
        now = datetime.now(timezone.utc)
        sigs = [
            now - timedelta(days=40),
            now - timedelta(days=35),
            now - timedelta(days=2),
        ]
        self.assertFalse(should_generate_proposal(sigs, proposals_this_month=0))

    def test_at_monthly_cap_no(self):
        now = datetime.now(timezone.utc)
        sigs = [now, now, now]
        self.assertFalse(should_generate_proposal(sigs, proposals_this_month=3))


class SkillUpdateProposal(unittest.TestCase):
    def test_negative_feedback_yes(self):
        d = should_propose_skill_update(
            skill_id="event-outfit",
            feedback_count_last_30d=1,
            proposals_this_month=0,
        )
        self.assertTrue(d.should_propose_update)

    def test_no_feedback_no(self):
        d = should_propose_skill_update(
            skill_id="event-outfit",
            feedback_count_last_30d=0,
            proposals_this_month=0,
        )
        self.assertFalse(d.should_propose_update)

    def test_at_monthly_cap_no(self):
        d = should_propose_skill_update(
            skill_id="event-outfit",
            feedback_count_last_30d=1,
            proposals_this_month=3,
        )
        self.assertFalse(d.should_propose_update)


class EvaluateTurnIntegration(unittest.TestCase):
    def test_clean_request_no_match(self):
        r = evaluate_turn(
            user_message="Can you help me design a logo for my bakery?",
            matched_skill_id=None,
        )
        self.assertIsNotNone(r.gap_signal)
        self.assertTrue(r.gap_signal.should_record_gap_signal)
        self.assertIsNone(r.feedback_type)

    def test_thumbs_down_returns_feedback(self):
        r = evaluate_turn(
            user_message="This is wrong, 👎",
            matched_skill_id="event-outfit",
        )
        self.assertEqual(r.feedback_type, "negative")
        self.assertEqual(r.feedback_skill_id, "event-outfit")

    def test_thanks_returns_positive(self):
        r = evaluate_turn(
            user_message="Thanks!",
            matched_skill_id="event-outfit",
        )
        self.assertEqual(r.feedback_type, "positive")


if __name__ == "__main__":
    unittest.main()
