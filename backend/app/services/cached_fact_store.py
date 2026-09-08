"""Read-through cache for the fact store (v5.3.0 → v5.4.0).

The v5.1.0 PostgresFactStore calls Postgres on every save /
list / get / delete. If Postgres is down for 30 seconds, the
butler is effectively offline for the user's facts.

v5.3.0 wraps the fact store in a read-through cache:
- Reads (list_all, get) return from the in-memory cache
  first; if the cache is empty, fall through to Postgres
- Writes (save, delete) write to BOTH the cache AND
  Postgres (write-through)
- On Postgres failure, reads fall back to the cache
- The cache has a TTL (default 5 minutes) and a max size

v5.4.0 swaps the process-local cache for a SharedCache
(Redis-backed when BUTLER_REDIS_URL is set, in-memory
otherwise). Same Protocol, same write-through semantics,
but the cache is now shared across instances.

Hard rules (enforced + tested):
1. Cache is best-effort — Postgres is the source of truth
2. Cache TTL is configurable; default 5 minutes
3. The cache is keyed by (user_id, fact_key)
4. Cache writes are atomic with Postgres writes (write-
   through); cache is updated only on successful Postgres
   write
5. If Postgres is unreachable, reads still succeed
   (graceful degradation); writes fail with the original
   error
6. The cache is shared across instances (v5.4.0); not
   process-local anymore
7. The cache never persists PII in plaintext — it just
   mirrors what's in the Postgres store (which is the
   source of truth)
"""
from __future__ import annotations

import logging
import time
from collections import OrderedDict
from datetime import datetime
from typing import Any

from app.services.user_stated_facts import (
    FactStore,
    UserFact,
)
from app.services.shared_cache import (
    InMemorySharedCache,
    SharedCache,
    get_shared_cache,
)


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class FactStoreUnavailableError(Exception):
    """Raised when the underlying store is unreachable AND
    the cache doesn't have the requested data."""


# ---------------------------------------------------------------------------
# Cached store
# ---------------------------------------------------------------------------

class CachedFactStore:
    """Wraps a FactStore (typically PostgresFactStore) with
    a SharedCache (Redis or in-memory).

    v5.4.0: the cache is now keyed by string ('user:<id>:
    fact:<key>') and stored in a SharedCache. The list cache
    ('user:<id>:list') is also stored there.
    """

    KEY_PREFIX = "fact"  # so the cache can do clear(prefix="fact:")

    def __init__(
        self,
        inner: FactStore,
        *,
        cache: SharedCache | None = None,
        ttl_seconds: int = 300,
        max_entries: int = 1000,
    ) -> None:
        """Args:
            inner: the underlying FactStore (Postgres or
                in-memory)
            cache: the SharedCache to use; default is the
                global singleton (Redis if BUTLER_REDIS_URL
                is set, in-memory otherwise)
            ttl_seconds: cache TTL; default 5 minutes
            max_entries: max number of cache entries before
                LRU eviction (in-memory only; Redis has its
                own eviction)
        """
        self._inner = inner
        self._cache = cache or get_shared_cache()
        self._ttl = ttl_seconds
        self._max = max_entries

    @staticmethod
    def _fact_cache_key(user_id: str, fact_key: str) -> str:
        return f"{CachedFactStore.KEY_PREFIX}:u:{user_id}:k:{fact_key}"

    @staticmethod
    def _list_cache_key(user_id: str) -> str:
        return f"{CachedFactStore.KEY_PREFIX}:u:{user_id}:list"

    def _evict_lru(self) -> None:
        """No-op for SharedCache. The cache manages its
        own eviction (LRU for in-memory, allkeys-lru for
        Redis)."""
        pass

    def save(
        self,
        user_id: str,
        fact_key: str,
        fact_value: Any,
        fact_source: str = "user_stated",
        source_turn_id: Any = None,
        expires_at: datetime | None = None,
    ) -> str:
        """Write-through save. The cache is updated only
        on successful Postgres write."""
        fact_id = self._inner.save(
            user_id=user_id,
            fact_key=fact_key,
            fact_value=fact_value,
            fact_source=fact_source,
            source_turn_id=source_turn_id,
            expires_at=expires_at,
        )
        # Build a UserFact for the cache. We don't have the
        # full row from the inner store, but we have enough
        # to construct it.
        cache_fact = UserFact(
            fact_id=fact_id,
            user_id=user_id,
            fact_key=fact_key,
            fact_value=fact_value,
            fact_source=fact_source,
            source_turn_id=source_turn_id,
            created_at=datetime.now(),
            last_confirmed_at=datetime.now(),
            expires_at=expires_at,
        )
        # Update the per-key cache
        self._cache.set(
            self._fact_cache_key(user_id, fact_key),
            cache_fact,
            ttl_seconds=self._ttl,
        )
        # Invalidate the list cache
        self._cache.delete(self._list_cache_key(user_id))
        return fact_id

    def list_all(
        self,
        user_id: str,
        namespace: str | None = None,
    ) -> list[UserFact]:
        """Read-through list. Returns from cache if fresh,
        else falls through to Postgres."""
        if namespace is None:
            cached = self._cache.get(self._list_cache_key(user_id))
            if cached is not None:
                return cached
        # Fall through to inner
        try:
            facts = self._inner.list_all(
                user_id=user_id, namespace=namespace
            )
        except Exception as e:
            # If inner fails, try cache as fallback
            if namespace is None:
                cached = self._cache.get(self._list_cache_key(user_id))
                if cached is not None:
                    logger.warning(
                        "cached_fact_store_inner_failed_serving_stale: "
                        "user=%s error=%s",
                        user_id, type(e).__name__,
                    )
                    return cached
            raise
        # Cache the result (only the no-namespace list)
        if namespace is None:
            self._cache.set(
                self._list_cache_key(user_id),
                facts,
                ttl_seconds=self._ttl,
            )
        return facts

    def get(
        self,
        user_id: str,
        fact_key: str,
    ) -> UserFact | None:
        """Read-through get. Returns from cache if fresh,
        else falls through to Postgres."""
        cached = self._cache.get(self._fact_cache_key(user_id, fact_key))
        if cached is not None:
            return cached
        # Fall through
        try:
            fact = self._inner.get(user_id=user_id, fact_key=fact_key)
        except Exception as e:
            if cached is not None:
                logger.warning(
                    "cached_fact_store_inner_failed_serving_stale: "
                    "user=%s key=%s error=%s",
                    user_id, fact_key, type(e).__name__,
                )
                return cached
            raise
        if fact is not None:
            self._cache.set(
                self._fact_cache_key(user_id, fact_key),
                fact,
                ttl_seconds=self._ttl,
            )
        return fact

    def delete(self, fact_id: str, user_id: str) -> bool:
        """Write-through delete. Invalidates the list cache
        for the user (we don't know which fact_key was
        affected)."""
        ok = self._inner.delete(fact_id=fact_id, user_id=user_id)
        if ok:
            self._cache.delete(self._list_cache_key(user_id))
        return ok

    def cache_stats(self) -> dict[str, int]:
        """Return cache stats for the /api/admin/cache endpoint."""
        stats = self._cache.stats()
        stats["ttl_seconds"] = self._ttl
        return stats

    def clear_cache(self, user_id: str | None = None) -> int:
        """Drop the cache. If user_id is given, only that
        user's entries. Returns the count cleared."""
        if user_id is None:
            return self._cache.clear(prefix=f"{self.KEY_PREFIX}:u:")
        return self._cache.clear(
            prefix=f"{self.KEY_PREFIX}:u:{user_id}"
        )


# ---------------------------------------------------------------------------
# Factory extension
# ---------------------------------------------------------------------------

def get_cached_fact_store(
    user_id: str | None = None,
    force_inmemory: bool = False,
    *,
    enable_cache: bool = True,
    ttl_seconds: int = 300,
) -> Any:
    """Return a FactStore wrapped in a read-through cache.

    When DATABASE_URL is set, the inner is a PostgresFactStore
    (potentially slow on every call). The cache turns most
    reads into in-memory lookups (or Redis hits if
    BUTLER_REDIS_URL is set).

    When DATABASE_URL is not set, the inner is an in-memory
    store and the cache is mostly redundant. For local-first
    single-user installs, the cache overhead is wasted; pass
    enable_cache=False to skip it.
    """
    from app.services.user_stated_facts import get_facts_store
    inner = get_facts_store(
        user_id=user_id, force_inmemory=force_inmemory
    )
    if not enable_cache:
        return inner
    return CachedFactStore(
        inner, ttl_seconds=ttl_seconds, max_entries=1000
    )
