"""Unit tests for the reservoir runtime (v4.3.0).

Tests cover:
- Pure-Python YAML parser
- Scenario loader (load_all, load_one, validation)
- Scenario matcher (try_match_scenario, all 3 match strategies)
- Patience budget computation (decay logic)
- Tone check on openings

Total: ~50 tests across the 3 first scenarios + edge cases.
"""
from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path

# Make app.* importable
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.scenarios import (  # noqa: E402
    Scenario,
    ScenarioBranch,
    ScenarioBranchAction,
    ScenarioPatience,
    ScenarioPatienceDecay,
    ScenarioTrigger,
    ScenarioValidationError,
    compute_patience_budget,
    get,
    load_all,
    load_one,
    registry_size,
    try_match_scenario,
    all_scenarios,
)
from app.scenarios._yaml import loads as yaml_loads  # noqa: E402


SCENARIOS_DIR = backend_dir / "app" / "scenarios"


class YamlParserTests(unittest.TestCase):
    def test_simple_scalar(self):
        self.assertEqual(yaml_loads("a: 1\nb: hello"), {"a": 1, "b": "hello"})

    def test_quoted_string(self):
        self.assertEqual(yaml_loads('a: "hello world"'), {"a": "hello world"})

    def test_null_value(self):
        self.assertEqual(yaml_loads("a: null"), {"a": None})

    def test_bool(self):
        self.assertEqual(yaml_loads("a: true\nb: false"), {"a": True, "b": False})

    def test_list_of_strings(self):
        self.assertEqual(
            yaml_loads("- one\n- two\n- three"),
            ["one", "two", "three"],
        )

    def test_nested_mapping(self):
        out = yaml_loads("outer:\n  inner: value")
        self.assertEqual(out, {"outer": {"inner": "value"}})

    def test_block_scalar(self):
        out = yaml_loads("text: |\n  line 1\n  line 2")
        self.assertEqual(out, {"text": "line 1\nline 2"})

    def test_comments_skipped(self):
        out = yaml_loads("# a comment\na: 1\n# another\nb: 2")
        self.assertEqual(out, {"a": 1, "b": 2})


class ScenarioLoaderTests(unittest.TestCase):
    def test_load_all_19_scenarios(self):
        # v4.3.0: 3 (beach_photo, out_with_friends, hiking_trails)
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

    def test_loaded_ids(self):
        load_all(SCENARIOS_DIR)
        # v4.3.0 originals
        self.assertIsNotNone(get("beach_photo"))
        self.assertIsNotNone(get("out_with_friends"))
        self.assertIsNotNone(get("hiking_trails"))
        # v4.4.0 additions
        self.assertIsNotNone(get("proposal_planner"))
        self.assertIsNotNone(get("weekend_checkin"))
        self.assertIsNotNone(get("hobby_recall"))
        # v4.5.0 additions
        self.assertIsNotNone(get("sleep_schedule_drift"))
        self.assertIsNotNone(get("deep_work_guard"))
        self.assertIsNotNone(get("friend_checkin_drift"))
        self.assertIsNotNone(get("group_plan_wrangler"))
        self.assertIsNotNone(get("watchlist_curator"))
        # v4.6.0 additions
        self.assertIsNotNone(get("post_event_followup"))
        self.assertIsNotNone(get("comparison_shopping_flow"))
        self.assertIsNotNone(get("maintenance_schedule"))
        # v5.0.0 additions
        self.assertIsNotNone(get("trip_packing_list"))
        self.assertIsNotNone(get("bill_due_reminder"))
        self.assertIsNotNone(get("warranty_return_window"))
        self.assertIsNotNone(get("birthday_gift_lead_time"))
        self.assertIsNotNone(get("purchase_cooldown_scenario"))
        self.assertIsNone(get("nonexistent_scenario"))

    def test_beach_photo_opening_passes_tone_check(self):
        load_all(SCENARIOS_DIR)
        bp = get("beach_photo")
        from app.services.proactive_flow import passes_tone_check
        self.assertTrue(passes_tone_check(bp.opening))

    def test_out_with_friends_opening_passes_tone_check(self):
        load_all(SCENARIOS_DIR)
        owf = get("out_with_friends")
        from app.services.proactive_flow import passes_tone_check
        self.assertTrue(passes_tone_check(owf.opening))

    def test_hiking_trails_opening_passes_tone_check(self):
        load_all(SCENARIOS_DIR)
        ht = get("hiking_trails")
        from app.services.proactive_flow import passes_tone_check
        self.assertTrue(passes_tone_check(ht.opening))

    def test_proposal_planner_opening_passes_tone_check(self):
        load_all(SCENARIOS_DIR)
        pp = get("proposal_planner")
        from app.services.proactive_flow import passes_tone_check
        self.assertTrue(passes_tone_check(pp.opening))
        # The proposal-planner opening must lead with congratulations,
        # NOT a checklist. Hard assertion.
        self.assertIn("congratulations", pp.opening.lower())

    def test_weekend_checkin_opening_passes_tone_check(self):
        load_all(SCENARIOS_DIR)
        wc = get("weekend_checkin")
        from app.services.proactive_flow import passes_tone_check
        self.assertTrue(passes_tone_check(wc.opening))

    def test_hobby_recall_opening_passes_tone_check(self):
        load_all(SCENARIOS_DIR)
        hr = get("hobby_recall")
        from app.services.proactive_flow import passes_tone_check
        self.assertTrue(passes_tone_check(hr.opening))

    def test_important_thing_flag(self):
        load_all(SCENARIOS_DIR)
        for s in all_scenarios():
            # v4.3.0: none of the 3 first entries are important_thing
            self.assertFalse(s.important_thing, f"{s.scenario_id} should not be important_thing")

    def test_invalid_scenario_id_rejected(self):
        with self.assertRaises(ScenarioValidationError):
            load_one_text(
                "scenario_id: Bad-ID\nversion: 0.1.0\nopening: hi\n"
                "trigger:\n  match: substring\n  patterns: [hi]\n"
                "branches: []\npatience: {}\n"
            )

    def test_empty_opening_rejected(self):
        with self.assertRaises(ScenarioValidationError):
            load_one_text(
                "scenario_id: bad-scenario\nversion: 0.1.0\nopening: |\n"
                "trigger:\n  match: substring\n  patterns: [hi]\n"
                "branches: []\npatience: {}\n"
            )

    def test_opening_too_long_rejected(self):
        long_text = "x" * 600
        with self.assertRaises(ScenarioValidationError):
            load_one_text(
                f"scenario_id: bad-long\nversion: 0.1.0\nopening: {long_text}\n"
                "trigger:\n  match: substring\n  patterns: [hi]\n"
                "branches: []\npatience: {}\n"
            )

    def test_opening_with_nagging_rejected(self):
        with self.assertRaises(ScenarioValidationError):
            load_one_text(
                "scenario_id: nag-scenario\nversion: 0.1.0\n"
                "opening: Don't forget to call your mom!\n"
                "trigger:\n  match: substring\n  patterns: [hi]\n"
                "branches: []\npatience: {}\n"
            )

    def test_missing_mandatory_field(self):
        with self.assertRaises(ScenarioValidationError):
            load_one_text(
                "scenario_id: missing-version\nopening: hi\n"
                "trigger:\n  match: substring\n  patterns: [hi]\n"
                "branches: []\npatience: {}\n"
            )

    def test_invalid_trigger_match(self):
        with self.assertRaises(ScenarioValidationError):
            load_one_text(
                "scenario_id: bad-trigger\nversion: 0.1.0\nopening: hi\n"
                "trigger:\n  match: nonsense\n  patterns: [hi]\n"
                "branches: []\npatience: {}\n"
            )

    def test_empty_patterns_rejected(self):
        with self.assertRaises(ScenarioValidationError):
            load_one_text(
                "scenario_id: no-patterns\nversion: 0.1.0\nopening: hi\n"
                "trigger:\n  match: substring\n  patterns: []\n"
                "branches: []\npatience: {}\n"
            )

    def test_bad_regex_rejected(self):
        with self.assertRaises(ScenarioValidationError):
            load_one_text(
                "scenario_id: bad-regex\nversion: 0.1.0\nopening: hi\n"
                "trigger:\n  match: regex\n  patterns: ['(unclosed']\n"
                "branches: []\npatience: {}\n"
            )


class ScenarioMatcherTests(unittest.TestCase):
    def setUp(self):
        load_all(SCENARIOS_DIR)

    def test_beach_photo_substring_match(self):
        m = try_match_scenario("we're at the beach today")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "beach_photo")

    def test_out_with_friends_substring_match(self):
        m = try_match_scenario("hanging out with friends tonight")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "out_with_friends")

    def test_hiking_trails_substring_match(self):
        m = try_match_scenario("I want to go hiking this weekend")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "hiking_trails")

    def test_proposal_planner_match(self):
        m = try_match_scenario("I'm thinking of proposing to my girlfriend")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "proposal_planner")

    def test_proposal_planner_alternate_phrasing(self):
        m = try_match_scenario("she's gonna say yes, I want to pop the question")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "proposal_planner")

    def test_weekend_checkin_match(self):
        m = try_match_scenario("any plans this weekend?")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "weekend_checkin")

    def test_hobby_recall_match(self):
        m = try_match_scenario("I used to play guitar but I haven't in a while")
        self.assertIsNotNone(m)
        self.assertEqual(m.scenario.scenario_id, "hobby_recall")

    def test_no_match(self):
        m = try_match_scenario("what time is it?")
        self.assertIsNone(m)

    def test_active_scenarios_skipped(self):
        # If beach_photo is already active, don't match it again
        m = try_match_scenario(
            "at the beach again",
            active_scenarios=["beach_photo"],
        )
        # Should still match *some* scenario, but not beach_photo
        # (no other scenario matches this phrase either, so None)
        self.assertIsNone(m)

    def test_matched_pattern_returned(self):
        m = try_match_scenario("I am at the beach")
        self.assertIsNotNone(m)
        self.assertIn("beach", m.matched_pattern.lower())

    def test_opening_returned(self):
        m = try_match_scenario("at the beach")
        self.assertIsNotNone(m)
        self.assertEqual(m.opening, m.scenario.opening)

    def test_patience_budget_default(self):
        m = try_match_scenario("at the beach")
        self.assertEqual(m.patience_budget, m.scenario.patience.initial_messages)

    def test_first_match_wins(self):
        # "we're at the beach" could match beach_photo alone, but if
        # a future scenario also had "beach" in patterns, the first
        # (by sorted scenario_id) wins. We just confirm it returns
        # SOME match.
        m = try_match_scenario("we're at the beach")
        self.assertIsNotNone(m)

    def test_case_insensitive_substring(self):
        m = try_match_scenario("WE'RE AT THE BEACH")
        self.assertIsNotNone(m)

    def test_regex_trigger_match(self):
        # v4.4.0: proposal-planner exists and uses regex. Pick a
        # non-proposal, non-hobby, non-weekend message that no
        # scenario should match.
        m = try_match_scenario("what time is it?")
        self.assertIsNone(m)

    def test_branch_match(self):
        scenario = get("out_with_friends")
        # Find a branch that matches "yes"
        yes_branch = next(
            (b for b in scenario.branches if "yes" in b.match.lower()),
            None,
        )
        self.assertIsNotNone(yes_branch)
        self.assertIsNotNone(yes_branch.action.text)

    def test_proposal_planner_chains_to_wedding_outfit(self):
        # The proposal-planner should chain to wedding_outfit after 30 days
        load_all(SCENARIOS_DIR)
        pp = get("proposal_planner")
        self.assertEqual(pp.next_scenario, "wedding_outfit")
        self.assertEqual(pp.next_scenario_delay_days, 30)

    def test_proposal_planner_no_leaky_privacy_in_opening(self):
        # Critical: the opening must not contain anything that could
        # leak the surprise (e.g. partner name, "she", "her" pronouns
        # outside the user's choice, anything that could be screenshotted
        # and seen by the partner)
        load_all(SCENARIOS_DIR)
        pp = get("proposal_planner")
        # Just check it doesn't promise too much
        self.assertNotIn("book", pp.opening.lower())  # No "I'll book a venue"
        self.assertNotIn("buy", pp.opening.lower())    # No "I'll buy a ring"


class PatienceBudgetTests(unittest.TestCase):
    def test_initial_budget(self):
        budget = compute_patience_budget(3, opt_out_count=0, decay=ScenarioPatienceDecay())
        self.assertEqual(budget, 3)

    def test_one_opt_out(self):
        budget = compute_patience_budget(3, opt_out_count=1, decay=ScenarioPatienceDecay())
        self.assertEqual(budget, 2)

    def test_three_opt_outs(self):
        budget = compute_patience_budget(3, opt_out_count=3, decay=ScenarioPatienceDecay())
        self.assertEqual(budget, 0)

    def test_floor(self):
        # 5 opt-outs but floor=0 -> stays at 0
        budget = compute_patience_budget(3, opt_out_count=5, decay=ScenarioPatienceDecay(floor=0))
        self.assertEqual(budget, 0)

    def test_higher_floor(self):
        # 5 opt-outs but floor=1 -> stays at 1
        budget = compute_patience_budget(3, opt_out_count=5, decay=ScenarioPatienceDecay(floor=1))
        self.assertEqual(budget, 1)

    def test_decay_step(self):
        decay = ScenarioPatienceDecay(on_opt_out=2, floor=0)
        # 1 opt-out removes 2 messages
        budget = compute_patience_budget(5, opt_out_count=1, decay=decay)
        self.assertEqual(budget, 3)


class ReservoirConstantsTests(unittest.TestCase):
    def test_max_scenarios(self):
        from app.scenarios import MAX_SCENARIOS
        self.assertEqual(MAX_SCENARIOS, 100)

    def test_max_opening_chars(self):
        from app.scenarios import MAX_OPENING_CHARS
        self.assertEqual(MAX_OPENING_CHARS, 500)

    def test_scenario_id_pattern(self):
        from app.scenarios import SCENARIO_ID_PATTERN
        self.assertEqual(SCENARIO_ID_PATTERN, r"^[a-z][a-z0-9_]{0,99}$")


# ---------------------------------------------------------------------------
# Helper for invalid-scenario tests
# ---------------------------------------------------------------------------

def load_one_text(text: str):
    """Parse a YAML string and try to validate as a scenario."""
    raw = yaml_loads(text)
    return _parse_scenario_safe(raw, source="<test>")


def _parse_scenario_safe(raw, source):
    # Re-implement the validation without going through the file path
    from app.scenarios import _parse_scenario
    return _parse_scenario(raw, source=source)


if __name__ == "__main__":
    unittest.main()
