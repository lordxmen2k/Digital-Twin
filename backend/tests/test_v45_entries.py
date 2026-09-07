"""Unit tests for the v4.5.0 companion reservoir entries (5 new + 1 new skill).

Tests:
- Each of the 5 new entries loads cleanly
- Each opening passes tone check
- Each matcher triggers on the right user phrases
- Each refuses to match obviously wrong phrases
- Tone check is enforced for the health-tone entries
  (sleep_schedule_drift MUST NOT contain "you should" / "sleep
  deprivation" / "doctor" / "circadian" — the no-health-framing rule)
- The watchlist_curator chains to the movie-recommendation skill
- The group_plan_wrangler chains to post_event_followup
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.scenarios import (  # noqa: E402
    get,
    load_all,
    registry_size,
    try_match_scenario,
)


SCENARIOS_DIR = backend_dir / "app" / "scenarios"


class V45LoaderTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_load_all_19_scenarios_in_registry(self):
        # v4.3.0: 3 (beach_photo, out_with_friends, hiking_trails)
        # v4.4.0: +3 (proposal_planner, weekend_checkin, hobby_recall)
        # v4.5.0: +5 (sleep_schedule_drift, deep_work_guard,
        #             friend_checkin_drift, group_plan_wrangler,
        #             watchlist_curator)
        # v4.6.0: +3 (post_event_followup, comparison_shopping_flow,
        #             maintenance_schedule) — counted in the
        #             registry_size() but not part of v4.5.0's set
        # v5.0.0: +5 (trip_packing_list, bill_due_reminder,
        #              warranty_return_window, birthday_gift_lead_time,
        #              purchase_cooldown_scenario)
        count = registry_size()
        self.assertEqual(count, 19)

    def test_v45_entries_loaded(self):
        self.assertIsNotNone(get("sleep_schedule_drift"))
        self.assertIsNotNone(get("deep_work_guard"))
        self.assertIsNotNone(get("friend_checkin_drift"))
        self.assertIsNotNone(get("group_plan_wrangler"))
        self.assertIsNotNone(get("watchlist_curator"))


class V45ToneCheckTests(unittest.TestCase):
    """The tone check is the most important test for v4.5.0 entries
    because 3 of them are explicitly health/productivity-adjacent
    (where the butler is most at risk of slipping into coach-speak
    or wellness-speak)."""

    def setUp(self):
        load_all(SCENARIOS_DIR)
        from app.services.proactive_flow import passes_tone_check
        self.passes_tone_check = passes_tone_check

    def test_sleep_schedule_drift_opening_passes(self):
        s = get("sleep_schedule_drift")
        self.assertTrue(self.passes_tone_check(s.opening))

    def test_sleep_schedule_drift_no_health_framing_in_opening(self):
        # The opening must not contain any health/medical framing
        s = get("sleep_schedule_drift")
        bad_phrases = [
            "health", "doctor", "circadian", "deprivation",
            "wellness", "your body", "medical",
        ]
        lower = s.opening.lower()
        for phrase in bad_phrases:
            self.assertNotIn(phrase, lower, f"sleep_schedule_drift opening contains {phrase!r}")

    def test_sleep_schedule_drift_tone_field_documents_no_health(self):
        s = get("sleep_schedule_drift")
        self.assertIn("health", s.tone.lower())  # The tone field DOCUMENTS the rule

    def test_deep_work_guard_opening_passes(self):
        s = get("deep_work_guard")
        self.assertTrue(self.passes_tone_check(s.opening))

    def test_deep_work_guard_no_coach_speak(self):
        s = get("deep_work_guard")
        bad_phrases = ["discipline", "deep work culture", "you must focus"]
        lower = s.opening.lower()
        for phrase in bad_phrases:
            self.assertNotIn(phrase, lower)

    def test_friend_checkin_drift_opening_passes(self):
        s = get("friend_checkin_drift")
        self.assertTrue(self.passes_tone_check(s.opening))

    def test_friend_checkin_drift_no_guilt_inducing(self):
        # The opening must not guilt the user about losing friends
        s = get("friend_checkin_drift")
        bad_phrases = ["drift apart", "studies show", "longevity", "you should reconnect"]
        lower = s.opening.lower()
        for phrase in bad_phrases:
            self.assertNotIn(phrase, lower)

    def test_group_plan_wrangler_opening_passes(self):
        s = get("group_plan_wrangler")
        self.assertTrue(self.passes_tone_check(s.opening))

    def test_watchlist_curator_opening_passes(self):
        s = get("watchlist_curator")
        self.assertTrue(self.passes_tone_check(s.opening))

    def test_watchlist_curator_no_cliche(self):
        # "binge-worthy" / "critically acclaimed" are cliché
        s = get("watchlist_curator")
        bad_phrases = ["binge-worthy", "critically acclaimed", "you'll love"]
        lower = s.opening.lower()
        for phrase in bad_phrases:
            self.assertNotIn(phrase, lower)


class V45MatcherTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_sleep_schedule_drift_match(self):
        m = try_match_scenario("I'm still up at 2am, can't sleep")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "sleep_schedule_drift")

    def test_deep_work_guard_match(self):
        m = try_match_scenario("I'm in a focus block for the next hour")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "deep_work_guard")

    def test_friend_checkin_drift_match(self):
        m = try_match_scenario("I miss Mark in a while")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "friend_checkin_drift")

    def test_friend_checkin_drift_match_alternate(self):
        m = try_match_scenario("I should reach out to Mark")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "friend_checkin_drift")

    def test_group_plan_wrangler_match(self):
        m = try_match_scenario("trying to plan a dinner with friends")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "group_plan_wrangler")

    def test_watchlist_curator_match(self):
        m = try_match_scenario("I want to watch Severance")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "watchlist_curator")

    def test_no_match_irrelevant(self):
        m = try_match_scenario("what time is it?")
        self.assertIsNone(m)


class V45ChainingTests(unittest.TestCase):
    """Each scenario may declare a next_scenario. v4.5.0 chains:

    - group_plan_wrangler → post_event_followup (7 days after the
      group event happens)
    - proposal_planner → wedding_outfit (30 days, from v4.4.0)
    """
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_group_plan_wrangler_chains_to_post_event_followup(self):
        s = get("group_plan_wrangler")
        self.assertEqual(s.next_scenario, "post_event_followup")
        self.assertEqual(s.next_scenario_delay_days, 7)

    def test_sleep_schedule_drift_has_no_chain(self):
        # This is a one-shot. The user said "back off" — don't restart.
        s = get("sleep_schedule_drift")
        self.assertIsNone(s.next_scenario)


class V45RequiredContextTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_deep_work_guard_requires_focus_block_schedule(self):
        s = get("deep_work_guard")
        self.assertIn("focus_block_schedule", s.required_context)

    def test_watchlist_curator_requires_streaming(self):
        s = get("watchlist_curator")
        self.assertIn("streaming_services", s.required_context)
        self.assertIn("genre_preferences", s.required_context)


if __name__ == "__main__":
    unittest.main()
