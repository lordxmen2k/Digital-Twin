"""v4.6.0 tests for the 3 new reservoir entries.

Tests load the 3 new scenarios (post_event_followup,
comparison_shopping_flow, maintenance_schedule) and verify:
- They load into the registry
- The 14-scenario count assertion passes
- They pass the opening tone check
- Their regex triggers match the expected user messages
- The "next_scenario" chain is set up correctly where applicable
- They have proper patience, important_thing, opt-out fields
- The tone content has no "nagging" / "reminder" / "missed" /
  "best" / "I recommend" / "hope you" patterns (per-scenario
  tone rules)
"""
import re
import unittest
from pathlib import Path

from pathlib import Path
from app.scenarios import (
    load_all,
    registry_size,
    get,
    try_match_scenario,
)
from app.services.proactive_flow import passes_tone_check

SCENARIOS_DIR = Path(__file__).resolve().parent.parent / "app" / "scenarios"


class NewEntriesLoaderTests(unittest.TestCase):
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
            "post_event_followup",
            "comparison_shopping_flow",
            "maintenance_schedule",
        ):
            self.assertIsNotNone(
                get(sid), f"missing scenario {sid}"
            )

    def test_chains_correctly(self):
        load_all(SCENARIOS_DIR)
        # post_event_followup is the chain target of group_plan_wrangler
        g = get("group_plan_wrangler")
        self.assertEqual(g.next_scenario, "post_event_followup")
        self.assertEqual(g.next_scenario_delay_days, 7)


class NewEntriesToneCheckTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_post_event_opening_passes_tone_check(self):
        pe = get("post_event_followup")
        self.assertTrue(passes_tone_check(pe.opening))

    def test_comparison_shopping_opening_passes_tone_check(self):
        cs = get("comparison_shopping_flow")
        self.assertTrue(passes_tone_check(cs.opening))

    def test_maintenance_schedule_opening_passes_tone_check(self):
        ms = get("maintenance_schedule")
        self.assertTrue(passes_tone_check(ms.opening))

    def test_post_event_opening_no_hope_you(self):
        # Per-scenario tone rule: never "hope you had a great time"
        pe = get("post_event_followup")
        self.assertNotIn("hope you", pe.opening.lower())

    def test_comparison_shopping_opening_no_i_recommend(self):
        # Per-scenario tone rule: never "I recommend" / "the best"
        cs = get("comparison_shopping_flow")
        self.assertNotIn("i recommend", cs.opening.lower())
        self.assertNotIn("the best", cs.opening.lower())

    def test_maintenance_opening_no_dont_forget(self):
        # Per-scenario tone rule: never "don't forget" / "just a reminder"
        ms = get("maintenance_schedule")
        self.assertNotIn("don't forget", ms.opening.lower())
        self.assertNotIn("just a reminder", ms.opening.lower())


class PostEventFollowupTriggerTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_we_just_got_back(self):
        m = try_match_scenario("we just got back from dinner")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "post_event_followup")

    def test_back_from_trip(self):
        m = try_match_scenario("back from the trip last weekend")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "post_event_followup")

    def test_just_saw_friend(self):
        m = try_match_scenario("just saw my friend Mark last night")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "post_event_followup")

    def test_had_dinner(self):
        m = try_match_scenario("we had a great dinner last night")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "post_event_followup")

    def test_chain_trigger(self):
        m = try_match_scenario("post_event_followup_chain")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "post_event_followup")


class PostEventFollowupOptOutTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_no_response_closes(self):
        pe = get("post_event_followup")
        # The "no / nope / I'm good" branch should close
        no_branches = [b for b in pe.branches if b.action.close]
        self.assertGreaterEqual(len(no_branches), 1)

    def test_patience_floor_is_0(self):
        pe = get("post_event_followup")
        self.assertEqual(pe.patience.decay.floor, 0)


class ComparisonShoppingTriggerTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_cant_decide(self):
        m = try_match_scenario("I can't decide between the Sony and the Bose")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "comparison_shopping_flow")

    def test_should_i_get(self):
        m = try_match_scenario("should I get the MacBook Pro or the Air?")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "comparison_shopping_flow")

    def test_comparing(self):
        m = try_match_scenario("comparing the iPhone 16 and the Pixel 9")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "comparison_shopping_flow")

    def test_pros_and_cons(self):
        m = try_match_scenario("pros and cons of both options")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "comparison_shopping_flow")


class ComparisonShoppingToneTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_no_verdict_branches(self):
        # The "I think / I'll go with / decided on" branch should
        # close (user has decided; butler backs off)
        cs = get("comparison_shopping_flow")
        decided = [
            b for b in cs.branches
            if "decided" in b.match or "going with" in b.match
        ]
        self.assertGreaterEqual(len(decided), 1)
        # The "decided" branch should close
        self.assertTrue(any(b.action.close for b in decided))

    def test_no_patience_overflow(self):
        cs = get("comparison_shopping_flow")
        self.assertEqual(cs.patience.decay.floor, 0)


class MaintenanceScheduleTriggerTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_remind_me(self):
        m = try_match_scenario("remind me to do the oil change every 90 days")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "maintenance_schedule")

    def test_dont_let_me_forget(self):
        m = try_match_scenario("don't let me forget the HVAC filter")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "maintenance_schedule")

    def test_need_to_schedule(self):
        m = try_match_scenario("I need to schedule the tire rotation")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "maintenance_schedule")

    def test_every_n_months(self):
        m = try_match_scenario("every 6 months I should change the air filter")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "maintenance_schedule")

    def test_chain_trigger(self):
        m = try_match_scenario("maintenance_schedule_chain")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "maintenance_schedule")


class MaintenanceScheduleOptOutTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_remove_branch_closes(self):
        ms = get("maintenance_schedule")
        cancel = [
            b for b in ms.branches
            if "cancel" in b.match or "remove" in b.match
        ]
        self.assertGreaterEqual(len(cancel), 1)
        self.assertTrue(any(b.action.close for b in cancel))

    def test_no_nag_branches(self):
        # None of the branches should say "don't forget" or
        # "just reminding" in their text
        ms = get("maintenance_schedule")
        for b in ms.branches:
            self.assertNotIn("don't forget", b.action.text.lower())
            self.assertNotIn("just reminding", b.action.text.lower())


class PatienceDecayTests(unittest.TestCase):
    """All 3 new scenarios should decay to 0 on opt-out and have
    floor=0 — butler should never nag once opted out."""

    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_all_floor_0(self):
        for sid in (
            "post_event_followup",
            "comparison_shopping_flow",
            "maintenance_schedule",
        ):
            s = get(sid)
            self.assertEqual(
                s.patience.decay.floor, 0,
                f"{sid} patience floor should be 0"
            )

    def test_all_on_opt_out_1(self):
        for sid in (
            "post_event_followup",
            "comparison_shopping_flow",
            "maintenance_schedule",
        ):
            s = get(sid)
            self.assertEqual(
                s.patience.decay.on_opt_out, 1,
                f"{sid} on_opt_out should be 1"
            )

    def test_all_important_thing_false(self):
        # None of these are "important-thing" overrides; they
        # respect opt-out
        for sid in (
            "post_event_followup",
            "comparison_shopping_flow",
            "maintenance_schedule",
        ):
            s = get(sid)
            self.assertFalse(
                s.important_thing,
                f"{sid} should not be an important-thing override"
            )


class TagsTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_all_have_opt_out_friendly_tag(self):
        for sid in (
            "post_event_followup",
            "comparison_shopping_flow",
            "maintenance_schedule",
        ):
            s = get(sid)
            self.assertIn(
                "opt-out-friendly", s.tags,
                f"{sid} should have opt-out-friendly tag"
            )

    def test_post_event_has_chain_tag(self):
        s = get("post_event_followup")
        self.assertIn("chains-from-group-plan-wrangler", s.tags)

    def test_maintenance_has_no_nag_tag(self):
        s = get("maintenance_schedule")
        self.assertIn("no-nag", s.tags)


if __name__ == "__main__":
    unittest.main()
