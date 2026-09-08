"""Shared cache (v5.4.0).

The v5.3.0 caches (CachedFactStore, IntegrationCache) are
process-local. They don't share state across instances.
For a single-instance local-first install, that's fine.
For a multi-instance install (the user runs the butler
on 2 machines, or runs multiple workers behind a load
balancer), each instance has its own cache and the
user's "what should I listen to?" gets answered by
different instances calling Spotify independently.

v5.4.0 ships a SharedCache Protocol with 2 implementations:
- InMemorySharedCache: the v5.3.0 behavior, process-local
- RedisSharedCache: multi-instance via Redis

The factory routes based on BUTLER_REDIS_URL (or REDIS_URL
in the env). If neither is set, falls back to in-memory.

Hard rules (enforced + tested):
1. Same Protocol for both implementations (drop-in)
2. The Protocol is generic (key, value, ttl) — both
   the fact store and the integration cache use it
3. Values are pickled bytes; the caller decides the
   serialization format
4. TTL is per-key (each key has its own expiry)
5. The Redis implementation uses atomic SET with EX
   (so a stale value can never be written)
6. Connection failures fall back to in-memory with a
   WARNING log (graceful degradation)
7. The cache never stores PII in plaintext — values
   are opaque to the cache (the caller decides what
   to put in)
"""
from __future__ import annotations

import json
import logging
import os
import pickle
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Protocol


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------

class SharedCache(Protocol):
    """A shared key-value cache with per-key TTL.

    Implementations: InMemorySharedCache, RedisSharedCache.
    Both implement the same Protocol. The factory picks
    one based on BUTLER_REDIS_URL.
    """

    def get(self, key: str) -> Any | None:
        """Return the value at `key`, or None if the key
        is missing or expired."""
        ...

    def set(
        self,
        key: str,
        value: Any,
        *,
        ttl_seconds: int = 300,
    ) -> None:
        """Set key=value with the given TTL. Overwrites
        any existing value."""
        ...

    def delete(self, key: str) -> bool:
        """Delete the key. Returns True if it existed,
        False if not."""
        ...

    def clear(self, prefix: str | None = None) -> int:
        """Delete all keys (or all keys starting with
        `prefix`). Returns the count deleted."""
        ...

    def stats(self) -> dict[str, Any]:
        """Return cache stats (size, hit rate, etc.) for
        the /api/admin/cache endpoint."""
        ...

    def is_connected(self) -> bool:
        """Is the cache backend connected and healthy?
        Returns True for in-memory, pings Redis for the
        Redis impl."""
        ...


# ---------------------------------------------------------------------------
# In-memory implementation
# ---------------------------------------------------------------------------

class InMemorySharedCache:
    """Process-local in-memory cache. v5.3.0 behavior.

    Uses OrderedDict to support LRU eviction. Per-key TTL
    with lazy expiry (checked on read, not on a timer).
    """

    def __init__(self, *, max_entries: int = 5000) -> None:
        self._cache: OrderedDict[str, tuple[Any, float]] = OrderedDict()
        self._max = max_entries
        self._hits = 0
        self._misses = 0

    def get(self, key: str) -> Any | None:
        now = time.time()
        entry = self._cache.get(key)
        if entry is None:
            self._misses += 1
            return None
        value, expires_at = entry
        if expires_at <= now:
            # Expired: drop + return None
            del self._cache[key]
            self._misses += 1
            return None
        # Move to end (LRU)
        self._cache.move_to_end(key)
        self._hits += 1
        return value

    def set(
        self,
        key: str,
        value: Any,
        *,
        ttl_seconds: int = 300,
    ) -> None:
        now = time.time()
        expires_at = now + ttl_seconds
        self._cache[key] = (value, expires_at)
        # Evict LRU if at capacity
        while len(self._cache) > self._max:
            self._cache.popitem(last=False)

    def delete(self, key: str) -> bool:
        if key in self._cache:
            del self._cache[key]
            return True
        return False

    def clear(self, prefix: str | None = None) -> int:
        if prefix is None:
            n = len(self._cache)
            self._cache.clear()
            return n
        keys = [k for k in self._cache if k.startswith(prefix)]
        for k in keys:
            del self._cache[k]
        return len(keys)

    def stats(self) -> dict[str, Any]:
        total = self._hits + self._misses
        hit_rate = self._hits / total if total > 0 else 0.0
        return {
            "backend": "in_memory",
            "size": len(self._cache),
            "max_entries": self._max,
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": hit_rate,
            "is_connected": True,
        }

    def is_connected(self) -> bool:
        return True


# ---------------------------------------------------------------------------
# Redis implementation
# ---------------------------------------------------------------------------

class RedisSharedCache:
    """Redis-backed shared cache. For multi-instance installs.

    Uses atomic SET with EX so a stale value can never
    be written. Connection failures fall back to in-memory
    with a WARNING log (graceful degradation).
    """

    def __init__(
        self,
        redis_url: str,
        *,
        namespace: str = "butler",
        fallback: SharedCache | None = None,
    ) -> None:
        """Args:
            redis_url: redis://host:port/db or
                rediss://... (TLS)
            namespace: all keys are prefixed with
                f"{namespace}:" so multiple butler installs
                can share the same Redis without collision
            fallback: cache to use when Redis is unreachable
                (default: an in-memory cache, so we degrade
                gracefully)
        """
        self._url = redis_url
        self._namespace = namespace
        self._fallback = fallback or InMemorySharedCache()
        self._client: Any = None
        self._connect_attempted = False
        self._hits = 0
        self._misses = 0

    def _connect(self) -> Any:
        """Lazy connect. Returns the Redis client or None
        on failure (and uses the fallback)."""
        if self._client is not None:
            return self._client
        if not self._connect_attempted:
            self._connect_attempted = True
            try:
                import redis
                self._client = redis.from_url(
                    self._url, decode_responses=False
                )
                # Ping to verify
                self._client.ping()
                logger.info(
                    "redis_cache_connected: url=%s namespace=%s",
                    self._url, self._namespace,
                )
            except Exception as e:
                logger.warning(
                    "redis_cache_unavailable: %s — falling back to in-memory",
                    type(e).__name__,
                )
                self._client = None
        return self._client

    def _key(self, key: str) -> str:
        return f"{self._namespace}:{key}"

    def get(self, key: str) -> Any | None:
        client = self._connect()
        if client is None:
            return self._fallback.get(key)
        try:
            blob = client.get(self._key(key))
        except Exception as e:
            logger.warning("redis_cache_get_failed: %s", type(e).__name__)
            return self._fallback.get(key)
        if blob is None:
            self._misses += 1
            return None
        try:
            value = pickle.loads(blob)
        except Exception as e:
            logger.warning(
                "redis_cache_unpickle_failed: %s",
                type(e).__name__,
            )
            return None
        self._hits += 1
        return value

    def set(
        self,
        key: str,
        value: Any,
        *,
        ttl_seconds: int = 300,
    ) -> None:
        client = self._connect()
        if client is None:
            self._fallback.set(key, value, ttl_seconds=ttl_seconds)
            return
        try:
            blob = pickle.dumps(value)
            # Atomic SET with EX. NX is False (we overwrite).
            client.set(self._key(key), blob, ex=ttl_seconds)
        except Exception as e:
            logger.warning("redis_cache_set_failed: %s", type(e).__name__)
            self._fallback.set(key, value, ttl_seconds=ttl_seconds)

    def delete(self, key: str) -> bool:
        client = self._connect()
        if client is None:
            return self._fallback.delete(key)
        try:
            n = client.delete(self._key(key))
        except Exception as e:
            logger.warning("redis_cache_delete_failed: %s", type(e).__name__)
            return self._fallback.delete(key)
        return n > 0

    def clear(self, prefix: str | None = None) -> int:
        client = self._connect()
        if client is None:
            return self._fallback.clear(prefix)
        try:
            if prefix is None:
                # Clear all keys in our namespace
                pattern = f"{self._namespace}:*"
                keys = list(client.scan_iter(match=pattern))
            else:
                pattern = f"{self._namespace}:{prefix}*"
                keys = list(client.scan_iter(match=pattern))
            if not keys:
                return 0
            n = client.delete(*keys)
        except Exception as e:
            logger.warning("redis_cache_clear_failed: %s", type(e).__name__)
            return self._fallback.clear(prefix)
        return n

    def stats(self) -> dict[str, Any]:
        client = self._connect()
        backend = "redis" if client is not None else "redis_fallback"
        total = self._hits + self._misses
        hit_rate = self._hits / total if total > 0 else 0.0
        stats: dict[str, Any] = {
            "backend": backend,
            "namespace": self._namespace,
            "url": self._url.split("@")[-1] if "@" in self._url else self._url,
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": hit_rate,
            "is_connected": client is not None,
        }
        if client is not None:
            try:
                stats["size"] = client.dbsize()
            except Exception:
                stats["size"] = -1
        else:
            stats["fallback_stats"] = self._fallback.stats()
        return stats

    def is_connected(self) -> bool:
        client = self._connect()
        if client is None:
            return False
        try:
            client.ping()
            return True
        except Exception:
            return False


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

_default_cache: SharedCache | None = None


def get_shared_cache(
    *,
    force_inmemory: bool = False,
) -> SharedCache:
    """Return the SharedCache for this install.

    - If BUTLER_REDIS_URL is set (or REDIS_URL) and not
      force_inmemory, returns a RedisSharedCache
    - Otherwise, returns an InMemorySharedCache

    v5.4.0 default: in-memory (for local-first single-user
    installs). The user opts in to multi-instance sharing
    by setting BUTLER_REDIS_URL.
    """
    global _default_cache
    if _default_cache is not None and not force_inmemory:
        return _default_cache
    if not force_inmemory:
        redis_url = (
            os.environ.get("BUTLER_REDIS_URL")
            or os.environ.get("REDIS_URL")
        )
        if redis_url:
            cache = RedisSharedCache(redis_url)
            # If Redis is unreachable, fall back transparently
            return cache
    cache = InMemorySharedCache()
    if not force_inmemory:
        _default_cache = cache
    return cache


def reset_shared_cache() -> None:
    """Test helper: clear the singleton so the next
    get_shared_cache() call creates a fresh one."""
    global _default_cache
    _default_cache = None
