"""v5.0 tests for the 5 new reservoir entries.

Covers:
- All 5 entries load (19 total in the registry, up from 14)
- Each passes the opening tone check
- Each has per-scenario tone rules
- Each has the right trigger patterns
- Each has proper patience, important_thing, opt-out fields
- Each has the right tags (opt-out-friendly, no-nag, etc.)
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from app.scenarios import (
    load_all,
    registry_size,
    get,
    try_match_scenario,
)
from app.services.proactive_flow import passes_tone_check


SCENARIOS_DIR = Path(__file__).resolve().parent.parent / "app" / "scenarios"


class V50LoaderTests(unittest.TestCase):
    def test_load_all_19_scenarios(self):
        # v4.3.0: 3
        # v4.4.0: +3 (proposal_planner, weekend_checkin, hobby_recall)
        # v4.5.0: +5 (sleep_schedule_drift, deep_work_guard,
        #             friend_checkin_drift, group_plan_wrangler,
        #             watchlist_curator)
        # v4.6.0: +3 (post_event_followup, comparison_shopping_flow,
        #             maintenance_schedule)
        # v5.0.0: +5 (trip_packing_list, bill_due_reminder,
        #              warranty_return_window, birthday_gift_lead_time,
        #              purchase_cooldown_scenario)
        count = load_all(SCENARIOS_DIR)
        self.assertEqual(count, 19)
        self.assertEqual(registry_size(), 19)

    def test_new_entries_present(self):
        load_all(SCENARIOS_DIR)
        for sid in (
            "trip_packing_list",
            "bill_due_reminder",
            "warranty_return_window",
            "birthday_gift_lead_time",
            "purchase_cooldown_scenario",
        ):
            self.assertIsNotNone(get(sid), f"missing {sid}")


class V50ToneCheckTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_trip_packing_list_opening_passes(self):
        e = get("trip_packing_list")
        self.assertTrue(passes_tone_check(e.opening))

    def test_bill_due_reminder_opening_passes(self):
        e = get("bill_due_reminder")
        self.assertTrue(passes_tone_check(e.opening))

    def test_warranty_return_window_opening_passes(self):
        e = get("warranty_return_window")
        self.assertTrue(passes_tone_check(e.opening))

    def test_birthday_gift_lead_time_opening_passes(self):
        e = get("birthday_gift_lead_time")
        self.assertTrue(passes_tone_check(e.opening))

    def test_purchase_cooldown_scenario_opening_passes(self):
        e = get("purchase_cooldown_scenario")
        self.assertTrue(passes_tone_check(e.opening))


class V50ToneRulesTests(unittest.TestCase):
    """Per-scenario tone rules. The opening + branch text must
    NOT contain the forbidden phrases. The 'tone' section
    (meta-documentation) DOES list these phrases in quotes as
    a checklist — that's expected, not a violation."""

    def _user_facing(self, e) -> str:
        """The text the user actually sees: opening + all branch texts."""
        parts = [e.opening]
        for b in e.branches:
            parts.append(b.action.text)
        return " ".join(parts).lower()

    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_trip_packing_no_recommendation_phrases(self):
        e = get("trip_packing_list")
        full = self._user_facing(e)
        for bad in ["definitely bring", "you should bring", "you must"]:
            self.assertNotIn(bad, full, f"trip_packing_list should not say {bad!r}")

    def test_bill_due_no_nag_words(self):
        e = get("bill_due_reminder")
        full = self._user_facing(e)
        for bad in ["don't forget", "just a reminder", "missed", "overdue", "haven't paid"]:
            self.assertNotIn(bad, full, f"bill_due_reminder should not say {bad!r}")

    def test_warranty_no_pressure_words(self):
        e = get("warranty_return_window")
        full = self._user_facing(e)
        for bad in ["last chance", "act now", "limited time", "before it's too late"]:
            self.assertNotIn(bad, full, f"warranty_return_window should not say {bad!r}")

    def test_birthday_no_recommendation(self):
        e = get("birthday_gift_lead_time")
        full = self._user_facing(e)
        for bad in ["i recommend", "they would love", "perfect gift", "based on my analysis"]:
            self.assertNotIn(bad, full, f"birthday_gift_lead_time should not say {bad!r}")

    def test_purchase_cooldown_no_financial_advice(self):
        e = get("purchase_cooldown_scenario")
        full = self._user_facing(e)
        for bad in ["are you sure", "do you really", "can you afford", "buyer's remorse"]:
            self.assertNotIn(bad, full, f"purchase_cooldown_scenario should not say {bad!r}")


class V50TriggerTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_trip_packing_trigger(self):
        for msg in [
            "we're going to Tokyo for 8 days",
            "we're taking a trip to Paris",
            "what should I pack for my trip",
        ]:
            m = try_match_scenario(msg)
            self.assertIsNotNone(
                m, f"trip_packing_list did not match: {msg!r}"
            )
            self.assertEqual(m.scenario.scenario_id, "trip_packing_list")

    def test_bill_due_trigger(self):
        for msg in [
            "my electric bill is due on the 15th",
            "remind me about my rent payment",
            "don't let me forget the internet bill",
        ]:
            m = try_match_scenario(msg)
            self.assertIsNotNone(
                m, f"bill_due_reminder did not match: {msg!r}"
            )
            self.assertEqual(m.scenario.scenario_id, "bill_due_reminder")

    def test_warranty_trigger(self):
        # Use phrases that are specific to warranty (not also matching
        # purchase_cooldown_scenario which has the "bought" pattern)
        for msg in [
            "the headphones are returnable until Sept 30",
            "remind me to return the camera",
            "the laptop is under warranty until next year",
        ]:
            m = try_match_scenario(msg)
            self.assertIsNotNone(
                m, f"warranty_return_window did not match: {msg!r}"
            )
            self.assertEqual(m.scenario.scenario_id, "warranty_return_window")

    def test_birthday_trigger(self):
        for msg in [
            "Maria's birthday is March 4",
            "remind me about Tom's birthday",
            "I need a gift for Mom",
            "I have to get a present for my sister",
        ]:
            m = try_match_scenario(msg)
            self.assertIsNotNone(
                m, f"birthday_gift_lead_time did not match: {msg!r}"
            )
            self.assertEqual(m.scenario.scenario_id, "birthday_gift_lead_time")

    def test_purchase_cooldown_trigger(self):
        for msg in [
            "I just bought a new TV",
            "I'm thinking about getting a new phone",
            "do you think I should buy that camera",
        ]:
            m = try_match_scenario(msg)
            self.assertIsNotNone(
                m, f"purchase_cooldown_scenario did not match: {msg!r}"
            )
            self.assertEqual(m.scenario.scenario_id, "purchase_cooldown_scenario")

    def test_chain_triggers(self):
        for sid, marker in [
            ("trip_packing_list", "trip_packing_list_chain"),
            ("bill_due_reminder", "bill_due_reminder_chain"),
            ("warranty_return_window", "warranty_return_window_chain"),
            ("birthday_gift_lead_time", "birthday_gift_lead_time_chain"),
            ("purchase_cooldown_scenario", "purchase_cooldown_scenario_chain"),
        ]:
            m = try_match_scenario(marker)
            self.assertIsNotNone(
                m, f"{sid} chain trigger {marker!r} did not match"
            )
            self.assertEqual(m.scenario.scenario_id, sid)


class V50PatienceDecayTests(unittest.TestCase):
    """All 5 new entries should decay to 0 on opt-out and have
    floor=0 — butler should never nag once opted out."""

    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_all_floor_0(self):
        for sid in (
            "trip_packing_list",
            "bill_due_reminder",
            "warranty_return_window",
            "birthday_gift_lead_time",
            "purchase_cooldown_scenario",
        ):
            s = get(sid)
            self.assertEqual(
                s.patience.decay.floor, 0,
                f"{sid} patience floor should be 0"
            )

    def test_all_important_thing_false(self):
        for sid in (
            "trip_packing_list",
            "bill_due_reminder",
            "warranty_return_window",
            "birthday_gift_lead_time",
            "purchase_cooldown_scenario",
        ):
            s = get(sid)
            self.assertFalse(
                s.important_thing,
                f"{sid} should not be an important-thing override"
            )


class V50TagsTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_all_have_opt_out_friendly(self):
        for sid in (
            "trip_packing_list",
            "bill_due_reminder",
            "warranty_return_window",
            "birthday_gift_lead_time",
            "purchase_cooldown_scenario",
        ):
            s = get(sid)
            self.assertIn(
                "opt-out-friendly", s.tags,
                f"{sid} should have opt-out-friendly tag"
            )

    def test_facts_using_entries_tagged(self):
        for sid in (
            "bill_due_reminder",
            "warranty_return_window",
            "birthday_gift_lead_time",
            "trip_packing_list",
        ):
            s = get(sid)
            self.assertIn(
                "uses-user-stated-facts", s.tags,
                f"{sid} should tag that it uses user-stated facts"
            )


class V50BranchCoverageTests(unittest.TestCase):
    """Each scenario should have a no/cancel/close branch."""

    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_all_have_cancel_branch(self):
        for sid in (
            "trip_packing_list",
            "bill_due_reminder",
            "warranty_return_window",
            "birthday_gift_lead_time",
            "purchase_cooldown_scenario",
        ):
            s = get(sid)
            cancel = [b for b in s.branches if "cancel" in b.match]
            self.assertGreaterEqual(
                len(cancel), 1,
                f"{sid} should have a cancel branch"
            )


if __name__ == "__main__":
    unittest.main()
