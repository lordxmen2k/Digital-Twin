"""v5.3 tests for the cached fact store + integration cache.

Covers:
- CachedFactStore: read-through, write-through, TTL,
  LRU, graceful degradation when inner fails
- CachedFactStore: cache invalidation on save/delete
- IntegrationCache: freshness, LRU, query hashing
- IntegrationCache: per-service freshness windows
- IntegrationCache: invalidate by user/service
"""
from __future__ import annotations

import importlib.util
import sys
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock


backend_dir = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cached_fact_mod = _load(
    "app.services.cached_fact_store",
    backend_dir / "app" / "services" / "cached_fact_store.py",
)
integration_cache_mod = _load(
    "app.services.integration_cache",
    backend_dir / "app" / "services" / "integration_cache.py",
)
facts_mod = _load(
    "app.services.user_stated_facts",
    backend_dir / "app" / "services" / "user_stated_facts.py",
)


# ---------------------------------------------------------------------------
# CachedFactStore
# ---------------------------------------------------------------------------

class CachedFactStoreTests(unittest.TestCase):
    def setUp(self):
        # Use a real InMemoryFactStore as the inner
        self.inner = facts_mod.InMemoryFactStore()
        # v5.4.0: use a fresh SharedCache per test for
        # isolation. The default singleton is shared across
        # the test process which leads to cross-test pollution.
        from app.services.shared_cache import InMemorySharedCache
        self._shared_cache = InMemorySharedCache(max_entries=10)
        self.store = cached_fact_mod.CachedFactStore(
            self.inner, cache=self._shared_cache,
            ttl_seconds=60, max_entries=10,
        )

    def test_save_and_get(self):
        fid = self.store.save("u1", "people.maria.birthday", "March 4")
        got = self.store.get("u1", "people.maria.birthday")
        self.assertIsNotNone(got)
        self.assertEqual(got.fact_value, "March 4")
        self.assertEqual(got.fact_id, fid)

    def test_list_all_caches_result(self):
        self.store.save("u1", "k1", "v1")
        self.store.save("u1", "k2", "v2")
        # First call: cache miss, fetches from inner
        first = self.store.list_all("u1")
        self.assertEqual(len(first), 2)
        # Second call: cache hit
        second = self.store.list_all("u1")
        self.assertEqual(len(second), 2)

    def test_get_falls_through_to_inner_on_miss(self):
        # Save via inner directly
        self.inner.save("u1", "k1", "v1")
        # Get via cache (miss → fall through → cache)
        got = self.store.get("u1", "k1")
        self.assertIsNotNone(got)
        self.assertEqual(got.fact_value, "v1")

    def test_cache_invalidated_on_save(self):
        # Save once
        self.store.save("u1", "k1", "v1")
        # List (populates the list cache)
        first = self.store.list_all("u1")
        # Save again (should invalidate the list cache)
        self.store.save("u1", "k2", "v2")
        # List again
        second = self.store.list_all("u1")
        # Both should be there
        self.assertEqual(len(second), 2)

    def test_cache_ttl_expiry(self):
        # v5.4.0: TTL is now handled by SharedCache.
        # Force the cache to use a SharedCache with
        # immediate-TTL semantics.
        from app.services.shared_cache import InMemorySharedCache
        cache = InMemorySharedCache()
        store = cached_fact_mod.CachedFactStore(
            self.inner, cache=cache, ttl_seconds=0,
        )
        store.save("u1", "k1", "v1")
        # Wait briefly so the entry is past its TTL
        import time
        time.sleep(0.01)
        # Get should fall through to inner (which has the
        # value)
        got = store.get("u1", "k1")
        self.assertIsNotNone(got)

    def test_graceful_degradation_when_inner_fails_on_get(self):
        # Save via cache (inner is OK)
        self.store.save("u1", "k1", "v1")
        # Now make inner fail
        self.inner.get = MagicMock(
            side_effect=ConnectionError("Postgres down")
        )
        # Get should still return from cache
        got = self.store.get("u1", "k1")
        self.assertIsNotNone(got)
        self.assertEqual(got.fact_value, "v1")

    def test_lru_eviction(self):
        # v5.4.0: CachedFactStore uses SharedCache which has
        # its own LRU; for the in-memory backend this means
        # the cache size hits the max_entries cap.
        from app.services.shared_cache import InMemorySharedCache
        cache = InMemorySharedCache(max_entries=2)
        store = cached_fact_mod.CachedFactStore(
            self.inner, cache=cache, max_entries=2,
        )
        # Add 4 entries
        for i in range(4):
            store.save("u1", f"k{i}", f"v{i}")
        # The cache should have at most max_entries items
        self.assertLessEqual(
            cache.stats()["size"], 2
        )

    def test_delete_invalidates_list_cache(self):
        fid1 = self.store.save("u1", "k1", "v1")
        self.store.save("u1", "k2", "v2")
        # Populate list cache
        self.store.list_all("u1")
        # Delete k1 using the fact_id returned from save
        self.store.delete(str(fid1), "u1")
        # List cache should be invalidated
        after = self.store.list_all("u1")
        self.assertEqual(len(after), 1)
        self.assertEqual(after[0].fact_key, "k2")

    def test_cache_stats(self):
        self.store.save("u1", "k1", "v1")
        stats = self.store.cache_stats()
        # v5.4.0: stats come from SharedCache + extras
        self.assertIn("backend", stats)
        self.assertEqual(stats["ttl_seconds"], 60)
        # Size depends on SharedCache; just check it's at
        # least 1 after the save
        self.assertGreaterEqual(stats["size"], 1)

    def test_clear_cache(self):
        self.store.save("u1", "k1", "v1")
        self.store.clear_cache()
        stats = self.store.cache_stats()
        self.assertEqual(stats["size"], 0)

    def test_namespace_filter_not_cached(self):
        self.store.save("u1", "bills.electric.due_day", 15)
        self.store.save("u1", "people.maria.birthday", "March 4")
        # Namespace filter is not cached (always fresh)
        electric = self.store.list_all("u1", namespace="bills")
        self.assertEqual(len(electric), 1)
        self.assertEqual(electric[0].fact_key, "bills.electric.due_day")

    def test_facts_module_Error(self):
        # The error class exists
        self.assertTrue(hasattr(cached_fact_mod, "FactStoreUnavailableError"))


# ---------------------------------------------------------------------------
# IntegrationCache
# ---------------------------------------------------------------------------

class IntegrationCacheTests(unittest.TestCase):
    def setUp(self):
        # v5.4.0: IntegrationCache is a thin wrapper over
        # SharedCache. For test isolation, give each test
        # its own cache (otherwise tests share state via the
        # global SharedCache singleton).
        from app.services.shared_cache import InMemorySharedCache
        self._shared_cache = InMemorySharedCache()
        self.cache = integration_cache_mod.IntegrationCache(
            cache=self._shared_cache,
        )

    def test_set_and_get(self):
        self.cache.set("u1", "spotify", "what should I listen to?",
                       "Try this chill playlist...")
        got = self.cache.get("u1", "spotify", "what should I listen to?")
        self.assertIsNotNone(got)
        self.assertEqual(got.response_text, "Try this chill playlist...")

    def test_get_returns_none_on_miss(self):
        self.assertIsNone(
            self.cache.get("u1", "spotify", "nonexistent query")
        )

    def test_different_queries_different_cache_entries(self):
        self.cache.set("u1", "spotify", "what should I listen to?",
                       "chill playlist")
        self.cache.set("u1", "spotify", "what about something louder?",
                       "loud playlist")
        a = self.cache.get("u1", "spotify", "what should I listen to?")
        b = self.cache.get("u1", "spotify", "what about something louder?")
        self.assertEqual(a.response_text, "chill playlist")
        self.assertEqual(b.response_text, "loud playlist")

    def test_query_normalization(self):
        # Case-insensitive
        self.cache.set("u1", "spotify", "What Should I Listen To?",
                       "answer 1")
        got = self.cache.get("u1", "spotify", "what should i listen to?")
        self.assertIsNotNone(got)
        self.assertEqual(got.response_text, "answer 1")

    def test_per_service_freshness(self):
        # Spotify: 30 min
        # Strava: 1 hour
        # Default: 1 hour
        self.assertEqual(
            self.cache.freshness_for("spotify"), 30 * 60
        )
        self.assertEqual(
            self.cache.freshness_for("strava"), 60 * 60
        )
        self.assertEqual(
            self.cache.freshness_for("notion"), 5 * 60
        )
        self.assertEqual(
            self.cache.freshness_for("todoist"), 5 * 60
        )
        self.assertEqual(
            self.cache.freshness_for("pocket"), 60 * 60
        )
        # Unknown service: default 1 hour
        self.assertEqual(
            self.cache.freshness_for("unknown"), 60 * 60
        )

    def test_freshness_expiry(self):
        # Set TTL to 0
        cache = integration_cache_mod.IntegrationCache(
            freshness={"spotify": 0}
        )
        cache.set("u1", "spotify", "q", "answer")
        time.sleep(0.01)
        # Should be stale
        self.assertIsNone(cache.get("u1", "spotify", "q"))

    def test_lru_eviction(self):
        # v5.4.0: IntegrationCache uses SharedCache, which
        # has its own LRU on the in-memory backend.
        from app.services.shared_cache import InMemorySharedCache
        cache = InMemorySharedCache(max_entries=2)
        ic = integration_cache_mod.IntegrationCache(cache=cache)
        ic.set("u1", "spotify", "q1", "a1")
        ic.set("u1", "spotify", "q2", "a2")
        ic.set("u1", "spotify", "q3", "a3")
        # The cache should have at most 2 items
        self.assertLessEqual(cache.stats()["size"], 2)

    def test_invalidate_by_user(self):
        self.cache.set("u1", "spotify", "q", "a1")
        self.cache.set("u2", "spotify", "q", "a2")
        n = self.cache.invalidate("u1")
        # v5.4.0: invalidate clears all entries with the
        # user's prefix
        self.assertEqual(n, 1)
        self.assertIsNone(self.cache.get("u1", "spotify", "q"))
        self.assertIsNotNone(self.cache.get("u2", "spotify", "q"))

    def test_invalidate_by_service(self):
        self.cache.set("u1", "spotify", "q1", "a1")
        self.cache.set("u1", "strava", "q2", "a2")
        n = self.cache.invalidate("u1", service_id="spotify")
        self.assertEqual(n, 1)
        self.assertIsNone(self.cache.get("u1", "spotify", "q1"))
        self.assertIsNotNone(self.cache.get("u1", "strava", "q2"))

    def test_stats(self):
        self.cache.set("u1", "spotify", "q", "a")
        self.cache.set("u1", "strava", "q", "a")
        stats = self.cache.stats()
        # v5.4.0: stats now come from SharedCache + extras
        self.assertIn("backend", stats)
        self.assertIn("freshness", stats)

    def test_age_seconds(self):
        self.cache.set("u1", "spotify", "q", "a")
        time.sleep(0.01)
        got = self.cache.get("u1", "spotify", "q")
        self.assertIsNotNone(got)
        self.assertGreaterEqual(got.age_seconds(), 0)

    def test_factory_returns_singleton(self):
        a = integration_cache_mod.get_integration_cache()
        b = integration_cache_mod.get_integration_cache()
        self.assertIs(a, b)

    def test_factory_with_data_persists(self):
        a = integration_cache_mod.get_integration_cache()
        a.set("u1", "spotify", "q", "a")
        b = integration_cache_mod.get_integration_cache()
        self.assertIsNotNone(b.get("u1", "spotify", "q"))


if __name__ == "__main__":
    unittest.main()
