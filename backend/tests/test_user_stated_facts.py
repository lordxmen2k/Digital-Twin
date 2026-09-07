"""v5.0 tests for the user_stated_facts primitive.

Covers:
- Pure validators: is_valid_fact_key, is_valid_fact_value,
  is_valid_fact_source, validate_fact
- Pure logic: is_fact_expired, filter_active, render_fact_for_prompt,
  group_facts_by_namespace
- InMemoryFactStore: save / list_all / get / delete
- Multi-user isolation
- Source / namespace filtering
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path


backend_dir = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


mod = _load(
    "app.services.user_stated_facts",
    backend_dir / "app" / "services" / "user_stated_facts.py",
)


# Convenience aliases
is_valid_fact_key = mod.is_valid_fact_key
is_valid_fact_value = mod.is_valid_fact_value
is_valid_fact_source = mod.is_valid_fact_source
validate_fact = mod.validate_fact
is_fact_expired = mod.is_fact_expired
filter_active = mod.filter_active
render_fact_for_prompt = mod.render_fact_for_prompt
group_facts_by_namespace = mod.group_facts_by_namespace
InMemoryFactStore = mod.InMemoryFactStore
UserFact = mod.UserFact
FACT_KEY_MAX_LEN = mod.FACT_KEY_MAX_LEN
FACT_VALUE_MAX_CHARS = mod.FACT_VALUE_MAX_CHARS


def _make_fact(
    fact_key: str = "bills.electric.due_day",
    fact_value=15,
    expires_at: datetime | None = None,
    last_confirmed_at: datetime | None = None,
) -> UserFact:
    now = last_confirmed_at or datetime.now(timezone.utc)
    return UserFact(
        fact_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        fact_key=fact_key,
        fact_value=fact_value,
        fact_source="user_stated",
        source_turn_id=None,
        created_at=now,
        last_confirmed_at=now,
        expires_at=expires_at,
    )


# ---------------------------------------------------------------------------
# Pure: is_valid_fact_key
# ---------------------------------------------------------------------------

class FactKeyValidationTests(unittest.TestCase):
    def test_valid_simple_key(self):
        self.assertTrue(is_valid_fact_key("favorite_color"))

    def test_valid_namespaced_key(self):
        self.assertTrue(is_valid_fact_key("bills.electric.due_day"))
        self.assertTrue(is_valid_fact_key("people.maria.birthday"))
        self.assertTrue(is_valid_fact_key("trips.tokyo.depart_date"))

    def test_valid_max_depth(self):
        # 0 to 4 subkeys (5 total segments max)
        self.assertTrue(is_valid_fact_key("a.b.c.d.e"))

    def test_invalid_too_deep(self):
        self.assertFalse(is_valid_fact_key("a.b.c.d.e.f"))

    def test_invalid_uppercase(self):
        self.assertFalse(is_valid_fact_key("Bills.electric"))
        self.assertFalse(is_valid_fact_key("BILLS"))

    def test_invalid_starts_with_digit(self):
        self.assertFalse(is_valid_fact_key("123abc"))

    def test_invalid_starts_with_dot(self):
        self.assertFalse(is_valid_fact_key(".bills"))

    def test_invalid_empty(self):
        self.assertFalse(is_valid_fact_key(""))

    def test_invalid_too_long(self):
        self.assertFalse(is_valid_fact_key("a" * (FACT_KEY_MAX_LEN + 1)))

    def test_invalid_hyphens(self):
        self.assertFalse(is_valid_fact_key("bills-electric"))


# ---------------------------------------------------------------------------
# Pure: is_valid_fact_value
# ---------------------------------------------------------------------------

class FactValueValidationTests(unittest.TestCase):
    def test_valid_primitives(self):
        self.assertTrue(is_valid_fact_value(None))
        self.assertTrue(is_valid_fact_value(True))
        self.assertTrue(is_valid_fact_value(False))
        self.assertTrue(is_valid_fact_value(42))
        self.assertTrue(is_valid_fact_value(3.14))
        self.assertTrue(is_valid_fact_value("hello"))

    def test_valid_lists(self):
        self.assertTrue(is_valid_fact_value([]))
        self.assertTrue(is_valid_fact_value([1, 2, 3]))
        self.assertTrue(is_valid_fact_value(["a", "b"]))
        self.assertTrue(is_valid_fact_value([1, "two", 3.0, True, None]))

    def test_valid_nested(self):
        self.assertTrue(is_valid_fact_value([[1, 2], [3, 4]]))
        self.assertTrue(is_valid_fact_value({"a": 1, "b": "two"}))

    def test_invalid_bytes(self):
        self.assertFalse(is_valid_fact_value(b"raw bytes"))

    def test_invalid_set(self):
        self.assertFalse(is_valid_fact_value({1, 2, 3}))

    def test_invalid_nested_bytes(self):
        self.assertFalse(is_valid_fact_value([1, 2, b"x"]))


# ---------------------------------------------------------------------------
# Pure: validate_fact
# ---------------------------------------------------------------------------

class ValidateFactTests(unittest.TestCase):
    def test_valid_fact(self):
        self.assertIsNone(validate_fact("bills.electric.due_day", 15))

    def test_invalid_key(self):
        self.assertIsNotNone(validate_fact("Bad-Key", 15))

    def test_invalid_value(self):
        self.assertIsNotNone(validate_fact("bills.x", {1, 2, 3}))

    def test_invalid_source(self):
        self.assertIsNotNone(validate_fact("bills.x", 15, fact_source="unknown"))

    def test_value_too_long(self):
        big_str = "x" * (FACT_VALUE_MAX_CHARS + 100)
        err = validate_fact("bills.x", big_str)
        self.assertIsNotNone(err)
        self.assertIn("too long", err)


# ---------------------------------------------------------------------------
# Pure: is_fact_expired / filter_active
# ---------------------------------------------------------------------------

class FactExpirationTests(unittest.TestCase):
    def test_fact_with_no_expiry_never_expires(self):
        f = _make_fact()
        self.assertFalse(is_fact_expired(f))

    def test_fact_with_future_expiry_not_expired(self):
        f = _make_fact(expires_at=datetime.now(timezone.utc) + timedelta(days=10))
        self.assertFalse(is_fact_expired(f))

    def test_fact_with_past_expiry_expired(self):
        f = _make_fact(expires_at=datetime.now(timezone.utc) - timedelta(days=1))
        self.assertTrue(is_fact_expired(f))

    def test_filter_active_removes_expired(self):
        now = datetime.now(timezone.utc)
        active = _make_fact(fact_key="active.x", expires_at=now + timedelta(days=10))
        expired = _make_fact(fact_key="expired.x", expires_at=now - timedelta(days=1))
        no_expiry = _make_fact(fact_key="no_expiry.x")
        result = filter_active([active, expired, no_expiry])
        self.assertEqual(len(result), 2)
        keys = {f.fact_key for f in result}
        self.assertIn("active.x", keys)
        self.assertIn("no_expiry.x", keys)
        self.assertNotIn("expired.x", keys)


# ---------------------------------------------------------------------------
# Pure: render_fact_for_prompt
# ---------------------------------------------------------------------------

class RenderFactForPromptTests(unittest.TestCase):
    def test_renders_string_value(self):
        f = _make_fact(fact_key="people.maria.birthday", fact_value="03-04")
        out = render_fact_for_prompt(f)
        self.assertIn("people.maria.birthday", out)
        self.assertIn("03-04", out)
        self.assertIn("user-stated", out)

    def test_renders_int_value(self):
        f = _make_fact(fact_key="bills.electric.due_day", fact_value=15)
        out = render_fact_for_prompt(f)
        self.assertIn("15", out)

    def test_renders_time_string(self):
        f = _make_fact(
            fact_key="bills.x",
            fact_value=15,
            last_confirmed_at=datetime.now(timezone.utc) - timedelta(days=3),
        )
        out = render_fact_for_prompt(f)
        self.assertIn("3 days ago", out)

    def test_renders_today(self):
        f = _make_fact(
            fact_key="bills.x",
            fact_value=15,
            last_confirmed_at=datetime.now(timezone.utc),
        )
        out = render_fact_for_prompt(f)
        self.assertIn("today", out)


# ---------------------------------------------------------------------------
# Pure: group_facts_by_namespace
# ---------------------------------------------------------------------------

class GroupFactsByNamespaceTests(unittest.TestCase):
    def test_groups_by_first_segment(self):
        facts = [
            _make_fact(fact_key="bills.electric.due_day", fact_value=15),
            _make_fact(fact_key="bills.gas.due_day", fact_value=10),
            _make_fact(fact_key="people.maria.birthday", fact_value="03-04"),
        ]
        groups = group_facts_by_namespace(facts)
        self.assertIn("bills", groups)
        self.assertIn("people", groups)
        self.assertEqual(len(groups["bills"]), 2)
        self.assertEqual(len(groups["people"]), 1)

    def test_empty_list(self):
        self.assertEqual(group_facts_by_namespace([]), {})


# ---------------------------------------------------------------------------
# InMemoryFactStore
# ---------------------------------------------------------------------------

class InMemoryFactStoreSaveTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryFactStore()
        self.user_id = "user-1"

    def test_save_returns_id(self):
        fid = self.store.save(
            user_id=self.user_id,
            fact_key="bills.electric.due_day",
            fact_value=15,
        )
        self.assertIsInstance(fid, str)
        self.assertGreater(len(fid), 0)

    def test_save_stores_fact(self):
        fid = self.store.save(
            user_id=self.user_id,
            fact_key="bills.electric.due_day",
            fact_value=15,
        )
        f = self.store.get(self.user_id, "bills.electric.due_day")
        self.assertIsNotNone(f)
        self.assertEqual(f.fact_key, "bills.electric.due_day")
        self.assertEqual(f.fact_value, 15)

    def test_save_with_explicit_source(self):
        self.store.save(
            user_id=self.user_id,
            fact_key="bills.x",
            fact_value=1,
            fact_source="learned_from_scenario",
        )
        f = self.store.get(self.user_id, "bills.x")
        self.assertEqual(f.fact_source, "learned_from_scenario")

    def test_save_with_expiry(self):
        expiry = datetime.now(timezone.utc) + timedelta(days=10)
        self.store.save(
            user_id=self.user_id,
            fact_key="warranties.laptop.returns_until",
            fact_value="2026-09-30",
            expires_at=expiry,
        )
        f = self.store.get(self.user_id, "warranties.laptop.returns_until")
        self.assertEqual(f.expires_at, expiry)


class InMemoryFactStoreUpdateTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryFactStore()
        self.user_id = "user-1"

    def test_save_updates_existing(self):
        fid1 = self.store.save(
            user_id=self.user_id,
            fact_key="bills.electric.due_day",
            fact_value=15,
        )
        fid2 = self.store.save(
            user_id=self.user_id,
            fact_key="bills.electric.due_day",
            fact_value=20,
        )
        # Same id (UPDATE, not INSERT)
        self.assertEqual(fid1, fid2)
        # New value
        f = self.store.get(self.user_id, "bills.electric.due_day")
        self.assertEqual(f.fact_value, 20)
        # Still only one fact
        self.assertEqual(len(self.store.list_all(self.user_id)), 1)


class InMemoryFactStoreListTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryFactStore()
        self.user_id = "user-1"
        self.store.save(self.user_id, "bills.electric.due_day", 15)
        self.store.save(self.user_id, "bills.gas.due_day", 10)
        self.store.save(self.user_id, "people.maria.birthday", "03-04")
        self.store.save(self.user_id, "trips.tokyo.duration_days", 8)

    def test_list_all_returns_all(self):
        all_facts = self.store.list_all(self.user_id)
        self.assertEqual(len(all_facts), 4)

    def test_list_with_namespace_filter(self):
        bills = self.store.list_all(self.user_id, namespace="bills")
        self.assertEqual(len(bills), 2)
        for f in bills:
            self.assertTrue(f.fact_key.startswith("bills."))

    def test_list_with_unknown_namespace(self):
        facts = self.store.list_all(self.user_id, namespace="nonexistent")
        self.assertEqual(len(facts), 0)


class InMemoryFactStoreGetTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryFactStore()
        self.user_id = "user-1"
        self.store.save(self.user_id, "bills.electric.due_day", 15)

    def test_get_existing(self):
        f = self.store.get(self.user_id, "bills.electric.due_day")
        self.assertIsNotNone(f)
        self.assertEqual(f.fact_value, 15)

    def test_get_unknown(self):
        self.assertIsNone(self.store.get(self.user_id, "nope"))


class InMemoryFactStoreDeleteTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryFactStore()
        self.user_id = "user-1"
        self.store.save(self.user_id, "bills.electric.due_day", 15)

    def test_delete_existing(self):
        all_before = self.store.list_all(self.user_id)
        fid = all_before[0].fact_id
        ok = self.store.delete(str(fid), self.user_id)
        self.assertTrue(ok)
        self.assertEqual(len(self.store.list_all(self.user_id)), 0)

    def test_delete_unknown_id(self):
        self.assertFalse(self.store.delete("nonexistent-id", self.user_id))

    def test_delete_wrong_user(self):
        all_before = self.store.list_all(self.user_id)
        fid = str(all_before[0].fact_id)
        self.assertFalse(self.store.delete(fid, "user-2"))


class MultiUserIsolationTests(unittest.TestCase):
    def test_users_have_separate_facts(self):
        store = InMemoryFactStore()
        store.save("u1", "bills.electric.due_day", 15)
        store.save("u2", "bills.electric.due_day", 20)
        self.assertEqual(
            store.get("u1", "bills.electric.due_day").fact_value, 15
        )
        self.assertEqual(
            store.get("u2", "bills.electric.due_day").fact_value, 20
        )

    def test_list_isolated_per_user(self):
        store = InMemoryFactStore()
        store.save("u1", "bills.x", 1)
        store.save("u1", "people.x", 2)
        store.save("u2", "trips.x", 3)
        self.assertEqual(len(store.list_all("u1")), 2)
        self.assertEqual(len(store.list_all("u2")), 1)


# ---------------------------------------------------------------------------
# Integration: scenario use case
# ---------------------------------------------------------------------------

class ScenarioIntegrationTests(unittest.TestCase):
    """Test the typical scenario flow:
    1. User states a fact in chat
    2. We save it
    3. Scenario fires later and reads the fact
    4. Scenario uses render_fact_for_prompt to display it
    """

    def test_bill_due_scenario_flow(self):
        store = InMemoryFactStore()
        user_id = "u1"
        # User says "my electric bill is due on the 20th"
        store.save(user_id, "bills.electric.due_day", 20)
        # Later, bill_due_reminder scenario fires
        f = store.get(user_id, "bills.electric.due_day")
        self.assertIsNotNone(f)
        rendered = render_fact_for_prompt(f)
        # The scenario's opening can use this rendered string
        self.assertIn("20", rendered)
        self.assertIn("bills.electric.due_day", rendered)

    def test_birthday_scenario_flow(self):
        store = InMemoryFactStore()
        user_id = "u1"
        store.save(user_id, "people.maria.birthday", "03-04")
        f = store.get(user_id, "people.maria.birthday")
        rendered = render_fact_for_prompt(f)
        self.assertIn("03-04", rendered)

    def test_warranty_scenario_flow(self):
        store = InMemoryFactStore()
        user_id = "u1"
        # User mentions a returnable laptop
        expiry = datetime.now(timezone.utc) + timedelta(days=14)
        store.save(
            user_id,
            "warranties.laptop.returns_until",
            "2026-09-30",
            expires_at=expiry,
        )
        f = store.get(user_id, "warranties.laptop.returns_until")
        # The fact is not yet expired
        self.assertFalse(is_fact_expired(f))
        # After the window closes, the fact is expired and
        # filter_active removes it from the scenario's view
        # (simulated by setting expiry to the past)
        expired = _make_fact(
            fact_key="warranties.old.returns_until",
            fact_value="2020-01-01",
            expires_at=datetime.now(timezone.utc) - timedelta(days=1),
        )
        self.assertTrue(is_fact_expired(expired))


if __name__ == "__main__":
    unittest.main()
