"""Unit tests for proactive_flow (v4.2.0).

6 tests covering the 5 good reasons, 6 bad reasons, tone check,
state machine, and capacity rules.
"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from app.services.proactive_flow import (
    GOOD_REASONS,
    BAD_REASONS,
    FlowState,
    MAX_MESSAGES_PER_FLOW,
    MAX_ACTIVE_FLOWS_PER_USER,
    can_send_message,
    can_start_new_flow,
    is_valid_trigger,
    passes_tone_check,
    advance_state,
    compute_next_action,
    build_wedding_initial_message,
    build_wedding_reminder_message,
    build_post_event_message,
)


class ProactiveFlowConstants(unittest.TestCase):
    def test_hard_rule_max_messages(self):
        self.assertEqual(MAX_MESSAGES_PER_FLOW, 3)

    def test_hard_rule_max_active_flows(self):
        self.assertEqual(MAX_ACTIVE_FLOWS_PER_USER, 1)

    def test_five_good_reasons(self):
        # Per design: 5 good reasons. Plus memory_recall_needed
        # from v3.8.0 (the 6th). The 5 v4.2.0-specific ones:
        self.assertIn("user_mentioned_event", GOOD_REASONS)
        self.assertIn("user_asked_unanswered", GOOD_REASONS)
        self.assertIn("user_inactive_too_long", GOOD_REASONS)
        self.assertIn("task_awaiting_user", GOOD_REASONS)
        self.assertIn("skill_proposal_pending", GOOD_REASONS)

    def test_six_bad_reasons(self):
        self.assertIn("user_engagement_low", BAD_REASONS)
        self.assertIn("re_engagement", BAD_REASONS)
        self.assertIn("streak_break", BAD_REASONS)
        self.assertIn("miss_you", BAD_REASONS)
        self.assertIn("free_trial_ending", BAD_REASONS)
        self.assertIn("boost_usage", BAD_REASONS)


class ProactiveFlowTriggerValidation(unittest.TestCase):
    def test_good_trigger_valid(self):
        self.assertTrue(is_valid_trigger("user_mentioned_event"))
        self.assertTrue(is_valid_trigger("task_awaiting_user"))

    def test_bad_trigger_invalid(self):
        self.assertFalse(is_valid_trigger("re_engagement"))
        self.assertFalse(is_valid_trigger("boost_usage"))

    def test_unknown_trigger_invalid(self):
        self.assertFalse(is_valid_trigger("made-up-reason"))


class ProactiveFlowToneCheck(unittest.TestCase):
    def test_clean_message_passes(self):
        self.assertTrue(passes_tone_check("Hey, the wedding is in 3 days!"))

    def test_dont_forget_fails(self):
        self.assertFalse(passes_tone_check("Don't forget the wedding!"))

    def test_just_reminding_fails(self):
        self.assertFalse(passes_tone_check("Just reminding you about the gift"))

    def test_miss_you_fails(self):
        self.assertFalse(passes_tone_check("We miss you! Come back!"))

    def test_havent_heard_fails(self):
        self.assertFalse(passes_tone_check("Haven't heard from you in a while"))

    def test_act_now_fails(self):
        self.assertFalse(passes_tone_check("Act now to book your outfit!"))


class ProactiveFlowStateMachine(unittest.TestCase):
    def test_pending_to_asked_on_send_initial(self):
        self.assertEqual(advance_state("pending", "send_initial"), "asked")

    def test_asked_to_asked_again(self):
        self.assertEqual(advance_state("asked", "send_followup"), "asked_again")

    def test_asked_again_expires(self):
        self.assertEqual(
            advance_state("asked_again", "followup_no_response"),
            "expired",
        )

    def test_responded_to_skill_triggered(self):
        self.assertEqual(
            advance_state("responded", "skill_triggered"),
            "skill_triggered",
        )

    def test_terminal_dont_transition(self):
        for terminal in ("done", "expired", "cancelled"):
            self.assertEqual(advance_state(terminal, "user_responded"), terminal)

    def test_cancel_from_any(self):
        for s in ("pending", "asked", "asked_again", "responded"):
            self.assertEqual(advance_state(s, "cancelled"), "cancelled")


class ProactiveFlowCapacity(unittest.TestCase):
    def test_can_start_under_limit(self):
        self.assertTrue(can_start_new_flow(0))

    def test_cannot_start_at_limit(self):
        self.assertFalse(can_start_new_flow(1))

    def test_can_send_message_under_max(self):
        f = FlowState(
            state="asked", messages_sent=1, paused=False,
            last_user_message_at=None, next_action_at=None,
            created_at=datetime.now(timezone.utc), finished_at=None,
        )
        self.assertTrue(can_send_message(f))

    def test_cannot_send_at_max(self):
        f = FlowState(
            state="asked", messages_sent=3, paused=False,
            last_user_message_at=None, next_action_at=None,
            created_at=datetime.now(timezone.utc), finished_at=None,
        )
        self.assertFalse(can_send_message(f))


class ProactiveFlowTiming(unittest.TestCase):
    def test_asked_next_action_24h(self):
        now = datetime.now(timezone.utc)
        nxt = compute_next_action("asked", now)
        self.assertIsNotNone(nxt)
        delta = (nxt - now).total_seconds()
        self.assertEqual(int(delta), 24 * 3600)

    def test_asked_again_next_action_24h(self):
        now = datetime.now(timezone.utc)
        nxt = compute_next_action("asked_again", now)
        self.assertIsNotNone(nxt)
        delta = (nxt - now).total_seconds()
        self.assertEqual(int(delta), 24 * 3600)

    def test_other_states_no_next_action(self):
        now = datetime.now(timezone.utc)
        self.assertIsNone(compute_next_action("pending", now))
        self.assertIsNone(compute_next_action("responded", now))


class ProactiveFlowMessages(unittest.TestCase):
    def test_wedding_initial_under_200_chars(self):
        msg = build_wedding_initial_message(
            "Mark's wedding", "2026-10-15"
        )
        self.assertLess(len(msg), 200)
        self.assertIn("Mark's wedding", msg)
        self.assertIn("2026-10-15", msg)

    def test_wedding_initial_passes_tone(self):
        msg = build_wedding_initial_message(
            "Mark's wedding", "2026-10-15"
        )
        self.assertTrue(passes_tone_check(msg))

    def test_wedding_reminder_includes_days(self):
        msg = build_wedding_reminder_message("Mark's wedding", "2026-10-15", 3)
        self.assertIn("3 days", msg)
        self.assertIn("Mark's wedding", msg)

    def test_post_event_singular(self):
        msg = build_post_event_message("Mark's wedding")
        self.assertIn("Mark's wedding", msg)


if __name__ == "__main__":
    unittest.main()
