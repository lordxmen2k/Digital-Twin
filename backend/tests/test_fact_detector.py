"""v5.1 tests for the fact detector.

Covers:
- HIGH-risk detection (SSN, credit card, phone, email, address,
  passwords, financial specifics) — never auto-stored
- LOW-risk detection (dates, durations, bill names, warranty
  items) — auto-stored
- MEDIUM-risk detection (names + relations, trips, purchases) —
  asked before stored
- Confidence floors: below-floor candidates filtered out
- Deduplication by fact_key (first match wins)
- Empty / whitespace messages return empty list
- Pure function: no LLM call, deterministic
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


backend_dir = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


mod = _load(
    "app.services.fact_detector",
    backend_dir / "app" / "services" / "fact_detector.py",
)

# Convenience aliases
detect_facts = mod.detect_facts
contains_high_risk = mod.contains_high_risk
auto_store_message = mod.auto_store_message
FactCandidate = mod.FactCandidate
RISK_LOW = mod.RISK_LOW
RISK_MEDIUM = mod.RISK_MEDIUM
RISK_HIGH = mod.RISK_HIGH


# ---------------------------------------------------------------------------
# HIGH-risk detection (never auto-stored)
# ---------------------------------------------------------------------------

class HighRiskDetectionTests(unittest.TestCase):
    def test_ssn_detected_as_high(self):
        self.assertTrue(contains_high_risk("My SSN is 123-45-6789"))

    def test_credit_card_detected_as_high(self):
        self.assertTrue(contains_high_risk("My card is 4111-1111-1111-1111"))

    def test_credit_card_no_dashes(self):
        self.assertTrue(contains_high_risk("4111111111111111"))

    def test_phone_detected_as_high(self):
        self.assertTrue(contains_high_risk("Call me at 555-123-4567"))

    def test_email_detected_as_high(self):
        self.assertTrue(contains_high_risk("Email me at user@example.com"))

    def test_address_detected_as_high(self):
        self.assertTrue(contains_high_risk("I live at 123 Main Street"))

    def test_password_detected_as_high(self):
        self.assertTrue(contains_high_risk("my password is hunter2"))

    def test_api_key_detected_as_high(self):
        self.assertTrue(contains_high_risk("My API key is abc123"))

    def test_dollar_amount_detected_as_high(self):
        # $X,XXX.XX pattern
        self.assertTrue(contains_high_risk("I owe them $1,234.56"))

    def test_clean_message_no_high(self):
        self.assertFalse(contains_high_risk("let's go to the beach tomorrow"))

    def test_high_risk_not_returned_by_detector(self):
        # Detector must NEVER return HIGH candidates
        cands = detect_facts("My SSN is 123-45-6789 and my birthday is March 4")
        for c in cands:
            self.assertNotEqual(c.risk, RISK_HIGH)


# ---------------------------------------------------------------------------
# Date extraction (LOW risk)
# ---------------------------------------------------------------------------

class DateExtractionTests(unittest.TestCase):
    def test_month_day_form(self):
        cands = detect_facts("My birthday is March 4")
        keys = [c.fact_key for c in cands]
        self.assertIn("dates.detected.03-04", keys)

    def test_abbreviated_month(self):
        cands = detect_facts("Sept 30 is the deadline")
        keys = [c.fact_key for c in cands]
        self.assertIn("dates.detected.09-30", keys)

    def test_on_the_15th(self):
        cands = detect_facts("My bill is due on the 15th")
        keys = [c.fact_key for c in cands]
        self.assertIn("dates.detected.day_15", keys)

    def test_slash_date(self):
        cands = detect_facts("The trip is 3/15")
        keys = [c.fact_key for c in cands]
        self.assertIn("dates.detected.03-15", keys)

    def test_next_tuesday(self):
        cands = detect_facts("Let's meet next Tuesday")
        keys = [c.fact_key for c in cands]
        # next Tuesday has no numeric date; just the day name
        self.assertTrue(any("tuesday" in k.lower() for k in keys))


# ---------------------------------------------------------------------------
# Duration extraction (LOW risk)
# ---------------------------------------------------------------------------

class DurationExtractionTests(unittest.TestCase):
    def test_every_n_days(self):
        cands = detect_facts("every 30 days I should change the filter")
        keys = [c.fact_key for c in cands]
        self.assertIn("cadence.detected.every_30_days", keys)

    def test_every_week(self):
        cands = detect_facts("I do this every week")
        keys = [c.fact_key for c in cands]
        self.assertIn("cadence.detected.every_week", keys)

    def test_every_3_months(self):
        cands = detect_facts("every 3 months I check the tires")
        keys = [c.fact_key for c in cands]
        self.assertIn("cadence.detected.every_3_months", keys)


# ---------------------------------------------------------------------------
# Name extraction (MEDIUM risk for relationship context)
# ---------------------------------------------------------------------------

class NameExtractionTests(unittest.TestCase):
    def test_possessive_birthday(self):
        cands = detect_facts("Maria's birthday is March 4")
        birthday = [c for c in cands if c.fact_key == "people.maria.birthday"]
        self.assertEqual(len(birthday), 1)
        self.assertEqual(birthday[0].risk, RISK_MEDIUM)

    def test_is_my_friend(self):
        cands = detect_facts("Tom is my friend from college")
        relation = [c for c in cands if "tom" in c.fact_key]
        self.assertEqual(len(relation), 1)
        self.assertEqual(relation[0].risk, RISK_MEDIUM)
        self.assertEqual(relation[0].fact_value, "friend")

    def test_my_mom_is_mary(self):
        cands = detect_facts("My mom is Mary")
        mary = [c for c in cands if "mary" in c.fact_key]
        self.assertEqual(len(mary), 1)
        self.assertEqual(mary[0].risk, RISK_MEDIUM)
        self.assertEqual(mary[0].fact_value, "mom")


# ---------------------------------------------------------------------------
# Bill extraction (LOW risk)
# ---------------------------------------------------------------------------

class BillExtractionTests(unittest.TestCase):
    def test_electric_bill(self):
        cands = detect_facts("My electric bill is due on the 15th")
        keys = [c.fact_key for c in cands]
        self.assertIn("bills.electric.type", keys)

    def test_rent_payment(self):
        cands = detect_facts("Our rent payment is on the 1st")
        keys = [c.fact_key for c in cands]
        self.assertIn("bills.rent.type", keys)

    def test_internet_bill(self):
        cands = detect_facts("I forgot the internet bill")
        keys = [c.fact_key for c in cands]
        self.assertIn("bills.internet.type", keys)


# ---------------------------------------------------------------------------
# Warranty extraction (LOW risk)
# ---------------------------------------------------------------------------

class WarrantyExtractionTests(unittest.TestCase):
    def test_returnable(self):
        cands = detect_facts("The laptop is returnable until Sept 30")
        keys = [c.fact_key for c in cands]
        self.assertIn("warranties.laptop.exists", keys)

    def test_under_warranty(self):
        cands = detect_facts("The camera is under warranty")
        keys = [c.fact_key for c in cands]
        self.assertIn("warranties.camera.exists", keys)


# ---------------------------------------------------------------------------
# Trip extraction (MEDIUM risk for future intent)
# ---------------------------------------------------------------------------

class TripExtractionTests(unittest.TestCase):
    def test_destination(self):
        cands = detect_facts("We're going to Tokyo for 8 days")
        destinations = [c for c in cands if c.fact_key == "trips.tokyo.destination"]
        self.assertEqual(len(destinations), 1)
        self.assertEqual(destinations[0].risk, RISK_MEDIUM)

    def test_duration(self):
        cands = detect_facts("We're going to Tokyo for 8 days")
        durations = [c for c in cands if "duration" in c.fact_key]
        self.assertEqual(len(durations), 1)
        self.assertEqual(durations[0].fact_value, 8)


# ---------------------------------------------------------------------------
# Purchase extraction (MEDIUM risk)
# ---------------------------------------------------------------------------

class PurchaseExtractionTests(unittest.TestCase):
    def test_just_bought(self):
        cands = detect_facts("I just bought a TV")
        purchases = [c for c in cands if "purchases" in c.fact_key]
        self.assertEqual(len(purchases), 1)
        self.assertEqual(purchases[0].risk, RISK_MEDIUM)
        self.assertEqual(purchases[0].fact_value, "tv")


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class EdgeCaseTests(unittest.TestCase):
    def test_empty_message(self):
        self.assertEqual(detect_facts(""), [])

    def test_whitespace_only(self):
        self.assertEqual(detect_facts("   \n\t  "), [])

    def test_no_facts_at_all(self):
        cands = detect_facts("hello there")
        self.assertEqual(cands, [])

    def test_deduplication_first_wins(self):
        cands = detect_facts("March 4 is the date and March 4 again")
        march4 = [c for c in cands if c.fact_key == "dates.detected.03-04"]
        # Only one (deduplicated)
        self.assertEqual(len(march4), 1)

    def test_high_risk_message_returns_empty_for_high(self):
        # HIGH-risk content is detected but not returned
        cands = detect_facts("My SSN is 123-45-6789")
        for c in cands:
            self.assertNotIn("ssn", c.fact_key.lower())
            self.assertNotIn("123-45-6789", str(c.fact_value))


# ---------------------------------------------------------------------------
# Confidence floors
# ---------------------------------------------------------------------------

class ConfidenceFloorTests(unittest.TestCase):
    def test_low_floor_filters_low_confidence(self):
        # High floor: nothing should pass
        cands = detect_facts("every week", low_floor=0.99)
        self.assertEqual(cands, [])

    def test_default_low_floor_is_permissive(self):
        cands = detect_facts("every week")
        self.assertGreater(len(cands), 0)

    def test_medium_floor_filters_medium(self):
        # High medium floor
        cands = detect_facts("I just bought a TV", medium_floor=0.99)
        purchases = [c for c in cands if "purchases" in c.fact_key]
        self.assertEqual(purchases, [])


# ---------------------------------------------------------------------------
# auto_store_message wiring
# ---------------------------------------------------------------------------

class AutoStoreMessageTests(unittest.TestCase):
    """The auto-store helper splits candidates into auto-stored
    (LOW) and asked (MEDIUM) groups, and stores the LOW ones
    via the provided FactStore."""

    def test_low_auto_stored_medium_returned(self):
        from app.services.user_stated_facts import InMemoryFactStore
        store = InMemoryFactStore()
        # Message with a LOW candidate (date) and a MEDIUM
        # candidate (trip destination)
        auto_stored, asked = auto_store_message(
            "Maria's birthday is March 4 and we're going to Tokyo next week",
            store=store,
            user_id="u1",
        )
        # The date is LOW -> auto-stored
        self.assertGreaterEqual(len(auto_stored), 1)
        # The trip destination is MEDIUM -> asked
        self.assertGreaterEqual(len(asked), 1)
        # The auto-stored fact is in the store
        self.assertEqual(len(store.list_all("u1")), len(auto_stored))

    def test_high_risk_not_stored_not_asked(self):
        from app.services.user_stated_facts import InMemoryFactStore
        store = InMemoryFactStore()
        # Pure HIGH-risk message
        auto_stored, asked = auto_store_message(
            "My SSN is 123-45-6789",
            store=store,
            user_id="u1",
        )
        self.assertEqual(auto_stored, [])
        self.assertEqual(asked, [])


if __name__ == "__main__":
    unittest.main()
