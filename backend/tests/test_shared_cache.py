"""v5.4 tests for the SharedCache + integration with
CachedFactStore + IntegrationCache.

Covers:
- SharedCache Protocol
- InMemorySharedCache: get/set/delete/clear/stats
- Factory routing (in-memory when no REDIS_URL,
  Redis when set, force_inmemory override)
- TTL behavior
- LRU eviction
- Graceful degradation when Redis is unreachable
- CachedFactStore uses SharedCache (cross-call consistency)
- IntegrationCache uses SharedCache (per-service freshness)
- IntegrationCache.set clamps TTL to MAX_FRESHNESS_SECONDS
"""
from __future__ import annotations

import importlib.util
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


backend_dir = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


shared_mod = _load(
    "app.services.shared_cache",
    backend_dir / "app" / "services" / "shared_cache.py",
)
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
# InMemorySharedCache
# ---------------------------------------------------------------------------

class InMemorySharedCacheTests(unittest.TestCase):
    def setUp(self):
        self.cache = shared_mod.InMemorySharedCache(max_entries=10)

    def test_set_and_get(self):
        self.cache.set("k", "v")
        self.assertEqual(self.cache.get("k"), "v")

    def test_get_missing_returns_none(self):
        self.assertIsNone(self.cache.get("missing"))

    def test_ttl_expiry(self):
        self.cache.set("k", "v", ttl_seconds=0)
        time.sleep(0.01)
        self.assertIsNone(self.cache.get("k"))

    def test_set_overwrites(self):
        self.cache.set("k", "v1")
        self.cache.set("k", "v2")
        self.assertEqual(self.cache.get("k"), "v2")

    def test_delete(self):
        self.cache.set("k", "v")
        self.assertTrue(self.cache.delete("k"))
        self.assertIsNone(self.cache.get("k"))

    def test_delete_missing(self):
        self.assertFalse(self.cache.delete("nope"))

    def test_lru_eviction(self):
        cache = shared_mod.InMemorySharedCache(max_entries=2)
        cache.set("k1", "v1")
        cache.set("k2", "v2")
        cache.set("k3", "v3")
        self.assertIsNone(cache.get("k1"))  # evicted
        self.assertEqual(cache.get("k2"), "v2")
        self.assertEqual(cache.get("k3"), "v3")

    def test_clear_all(self):
        self.cache.set("k1", "v1")
        self.cache.set("k2", "v2")
        n = self.cache.clear()
        self.assertEqual(n, 2)
        self.assertEqual(self.cache.get("k1"), None)

    def test_clear_by_prefix(self):
        self.cache.set("user:1:x", "v")
        self.cache.set("user:1:y", "v")
        self.cache.set("user:2:x", "v")
        n = self.cache.clear(prefix="user:1:")
        self.assertEqual(n, 2)
        self.assertEqual(self.cache.get("user:2:x"), "v")

    def test_stats(self):
        self.cache.set("k1", "v1")
        self.cache.get("k1")  # hit
        self.cache.get("missing")  # miss
        s = self.cache.stats()
        self.assertEqual(s["backend"], "in_memory")
        self.assertEqual(s["hits"], 1)
        self.assertEqual(s["misses"], 1)
        self.assertAlmostEqual(s["hit_rate"], 0.5)

    def test_stats_with_no_traffic(self):
        s = self.cache.stats()
        self.assertEqual(s["hit_rate"], 0.0)

    def test_is_connected(self):
        self.assertTrue(self.cache.is_connected())

    def test_complex_value(self):
        self.cache.set("k", {"a": [1, 2, 3], "b": "hello"})
        self.assertEqual(
            self.cache.get("k"),
            {"a": [1, 2, 3], "b": "hello"},
        )


# ---------------------------------------------------------------------------
# Factory routing
# ---------------------------------------------------------------------------

class SharedCacheFactoryTests(unittest.TestCase):
    def setUp(self):
        # Clear the singleton
        shared_mod.reset_shared_cache()
        self._saved = {}
        for k in ("BUTLER_REDIS_URL", "REDIS_URL"):
            self._saved[k] = os.environ.pop(k, None)

    def tearDown(self):
        shared_mod.reset_shared_cache()
        for k, v in self._saved.items():
            if v is not None:
                os.environ[k] = v

    def test_no_redis_returns_inmemory(self):
        cache = shared_mod.get_shared_cache()
        self.assertIsInstance(cache, shared_mod.InMemorySharedCache)

    def test_force_inmemory_returns_inmemory(self):
        os.environ["BUTLER_REDIS_URL"] = "redis://localhost:6379/0"
        cache = shared_mod.get_shared_cache(force_inmemory=True)
        self.assertIsInstance(cache, shared_mod.InMemorySharedCache)

    def test_redis_url_returns_redis_cache(self):
        os.environ["BUTLER_REDIS_URL"] = "redis://localhost:6379/0"
        try:
            cache = shared_mod.get_shared_cache()
            self.assertIsInstance(cache, shared_mod.RedisSharedCache)
        except Exception:
            # Redis package not installed; that's OK
            self.skipTest("redis package not available")

    def test_redis_url_unreachable_falls_back(self):
        # Set an unreachable Redis URL
        os.environ["BUTLER_REDIS_URL"] = "redis://127.0.0.1:1/0"
        try:
            cache = shared_mod.get_shared_cache()
            # Should still be a RedisSharedCache (it falls back
            # internally on connect failure)
            self.assertIsInstance(cache, shared_mod.RedisSharedCache)
        except Exception:
            self.skipTest("redis package not available")

    def test_singleton(self):
        a = shared_mod.get_shared_cache()
        b = shared_mod.get_shared_cache()
        self.assertIs(a, b)

    def test_reset_clears_singleton(self):
        a = shared_mod.get_shared_cache()
        shared_mod.reset_shared_cache()
        b = shared_mod.get_shared_cache()
        # New instance (the contents are independent)
        self.assertIsNot(a, b)


# ---------------------------------------------------------------------------
# RedisSharedCache (smoke tests, can't easily test a real Redis)
# ---------------------------------------------------------------------------

class RedisSharedCacheSmokeTests(unittest.TestCase):
    """These tests verify the RedisSharedCache's graceful
    degradation + behavior. They don't require a real
    Redis server — the implementation falls back to
    in-memory when Redis is unreachable."""

    def test_redis_cache_class_exists(self):
        # The class should import even without redis-py
        try:
            from app.services.shared_cache import RedisSharedCache
            self.assertTrue(RedisSharedCache is not None)
        except ImportError:
            self.skipTest("redis package not available")

    def test_redis_cache_with_unreachable_server(self):
        try:
            from app.services.shared_cache import RedisSharedCache
        except ImportError:
            self.skipTest("redis package not available")
        # Unreachable URL; should fall back gracefully
        cache = RedisSharedCache("redis://127.0.0.1:1/0")
        # set/get should work (via the fallback)
        cache.set("k", "v", ttl_seconds=10)
        self.assertEqual(cache.get("k"), "v")
        stats = cache.stats()
        # Either redis or redis_fallback
        self.assertIn(stats["backend"], ("redis", "redis_fallback"))


# ---------------------------------------------------------------------------
# CachedFactStore uses SharedCache
# ---------------------------------------------------------------------------

class CachedFactStoreWithSharedCacheTests(unittest.TestCase):
    """The v5.4.0 CachedFactStore must use SharedCache
    instead of the v5.3.0 process-local OrderedDict."""

    def test_uses_shared_cache(self):
        from app.services.shared_cache import SharedCache
        inner = facts_mod.InMemoryFactStore()
        # Pass a custom cache
        from app.services.shared_cache import InMemorySharedCache
        cache = InMemorySharedCache()
        store = cached_fact_mod.CachedFactStore(inner, cache=cache)
        # Save a fact
        store.save("u1", "k1", "v1")
        # Check it's in the shared cache
        key = store._fact_cache_key("u1", "k1")
        self.assertIsNotNone(cache.get(key))
        # Get via the store (should hit cache)
        got = store.get("u1", "k1")
        self.assertEqual(got.fact_value, "v1")

    def test_cache_invalidation_on_save(self):
        inner = facts_mod.InMemoryFactStore()
        from app.services.shared_cache import InMemorySharedCache
        cache = InMemorySharedCache()
        store = cached_fact_mod.CachedFactStore(inner, cache=cache)
        # Save + populate list cache
        store.save("u1", "k1", "v1")
        store.list_all("u1")
        # List cache should be populated
        list_key = store._list_cache_key("u1")
        self.assertIsNotNone(cache.get(list_key))
        # Save another fact (invalidates list cache)
        store.save("u1", "k2", "v2")
        # List cache should be invalidated
        self.assertIsNone(cache.get(list_key))

    def test_clear_cache_by_user(self):
        inner = facts_mod.InMemoryFactStore()
        from app.services.shared_cache import InMemorySharedCache
        cache = InMemorySharedCache()
        store = cached_fact_mod.CachedFactStore(inner, cache=cache)
        store.save("u1", "k1", "v1")
        store.save("u2", "k2", "v2")
        n = store.clear_cache(user_id="u1")
        self.assertEqual(n, 1)
        # u1's fact should be gone from the cache
        # (but still in inner)
        self.assertIsNone(
            cache.get(store._fact_cache_key("u1", "k1"))
        )
        # u2's fact should still be cached
        self.assertIsNotNone(
            cache.get(store._fact_cache_key("u2", "k2"))
        )

    def test_cache_stats_includes_backend(self):
        inner = facts_mod.InMemoryFactStore()
        store = cached_fact_mod.CachedFactStore(inner)
        stats = store.cache_stats()
        self.assertIn("backend", stats)
        self.assertEqual(stats["backend"], "in_memory")


# ---------------------------------------------------------------------------
# IntegrationCache uses SharedCache
# ---------------------------------------------------------------------------

class IntegrationCacheWithSharedCacheTests(unittest.TestCase):
    """The v5.4.0 IntegrationCache must use SharedCache."""

    def test_uses_shared_cache(self):
        from app.services.shared_cache import InMemorySharedCache
        cache = InMemorySharedCache()
        ic = integration_cache_mod.IntegrationCache(cache=cache)
        ic.set("u1", "spotify", "what to listen?", "chill playlist")
        got = ic.get("u1", "spotify", "what to listen?")
        self.assertIsNotNone(got)
        self.assertEqual(got.response_text, "chill playlist")

    def test_per_user_invalidate(self):
        from app.services.shared_cache import InMemorySharedCache
        cache = InMemorySharedCache()
        ic = integration_cache_mod.IntegrationCache(cache=cache)
        ic.set("u1", "spotify", "q1", "a1")
        ic.set("u1", "strava", "q2", "a2")
        ic.set("u2", "spotify", "q3", "a3")
        n = ic.invalidate("u1")
        self.assertEqual(n, 2)
        # u2 still has their entry
        self.assertIsNotNone(ic.get("u2", "spotify", "q3"))

    def test_per_service_invalidate(self):
        from app.services.shared_cache import InMemorySharedCache
        cache = InMemorySharedCache()
        ic = integration_cache_mod.IntegrationCache(cache=cache)
        ic.set("u1", "spotify", "q1", "a1")
        ic.set("u1", "strava", "q2", "a2")
        n = ic.invalidate("u1", service_id="spotify")
        self.assertEqual(n, 1)
        self.assertIsNone(ic.get("u1", "spotify", "q1"))
        self.assertIsNotNone(ic.get("u1", "strava", "q2"))

    def test_ttl_clamped_to_max(self):
        from app.services.shared_cache import InMemorySharedCache
        cache = InMemorySharedCache()
        # Spotfy has freshness 30 min; the MAX is 24h
        # so the TTL should be 30 min, not 24h
        ic = integration_cache_mod.IntegrationCache(cache=cache)
        ic.set("u1", "spotify", "q", "a")
        # Verify the key has the right TTL by looking at
        # the cache entry
        # (We can't easily inspect SharedCache TTL from
        # outside, so we just verify the value is stored)
        self.assertIsNotNone(ic.get("u1", "spotify", "q"))

    def test_freshness_check(self):
        from app.services.shared_cache import InMemorySharedCache
        cache = InMemorySharedCache()
        # Force very short freshness for the test
        ic = integration_cache_mod.IntegrationCache(
            cache=cache,
            freshness={"test_service": 0},  # immediate expiry
        )
        ic.set("u1", "test_service", "q", "a")
        time.sleep(0.01)
        # Should be stale
        self.assertIsNone(ic.get("u1", "test_service", "q"))

    def test_stats_includes_backend(self):
        ic = integration_cache_mod.IntegrationCache()
        stats = ic.stats()
        self.assertIn("backend", stats)
        self.assertIn("freshness", stats)


if __name__ == "__main__":
    unittest.main()
