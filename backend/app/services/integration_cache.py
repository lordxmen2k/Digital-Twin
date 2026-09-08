"""Integration skill cache with freshness (v5.3.0 → v5.4.0).

The v4.7.0 integration skills (Spotify, Strava, Notion,
Todoist, Pocket) fetch fresh data on every invocation. If
the user asks "what should I listen to?" 3 times in an
hour, that's 3 calls to Spotify's API. Slow + the rate
limit counts add up.

v5.3.0 ships a per-service freshness cache. The cache:
- Stores the most recent skill response per
  (user_id, service_id, query_hash)
- Has a per-service freshness window (Spotify: 30 min,
  Strava: 1 hour, Notion: 5 min, Todoist: 5 min, Pocket: 1
  hour)
- Returns the cached response if the freshness window
  hasn't expired

v5.4.0 swaps the process-local cache for a SharedCache
(Redis-backed when BUTLER_REDIS_URL is set, in-memory
otherwise). The freshness check stays in this module
(it's a per-entry attribute), but the storage layer is
shared.

Hard rules (enforced + tested):
1. Each service has its own freshness window
2. The cache is per-user (not shared across users, but
   shared across instances of the same user)
3. The cache is per-query-hash (different questions =
   different cache entries)
4. Shared across instances when Redis is configured
5. The user can force-refresh (the butler tells the user
   "I can check again" if they want a fresh fetch)
6. Cached responses include the fetched_at timestamp
   so the butler can say "12 min ago"
"""
from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from app.services.shared_cache import (
    SharedCache,
    get_shared_cache,
)


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Per-service freshness windows in seconds.
DEFAULT_FRESHNESS_SECONDS: dict[str, int] = {
    "spotify": 30 * 60,
    "strava": 60 * 60,
    "notion": 5 * 60,
    "todoist": 5 * 60,
    "pocket": 60 * 60,
}

# The freshness window is a max — we never cache for
# longer than this, even if the caller asks for a longer
# TTL.
MAX_FRESHNESS_SECONDS: int = 24 * 60 * 60  # 24h


# ---------------------------------------------------------------------------
# Cache entry
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CachedIntegrationResponse:
    """One cached response from an integration skill."""
    user_id: str
    service_id: str
    query_hash: str
    response_text: str
    fetched_at: float  # epoch seconds
    freshness_seconds: int
    source_data: dict[str, Any] = field(default_factory=dict)

    def is_fresh(self, now: float | None = None) -> bool:
        if now is None:
            now = time.time()
        return (now - self.fetched_at) < self.freshness_seconds

    def age_seconds(self, now: float | None = None) -> int:
        if now is None:
            now = time.time()
        return int(now - self.fetched_at)


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

class IntegrationCache:
    """Per-user, per-service, per-query integration response
    cache with freshness windows.

    v5.4.0: storage is delegated to a SharedCache (Redis
    or in-memory). Freshness is checked here, after
    fetching the entry from the cache.
    """

    KEY_PREFIX = "integration"

    def __init__(
        self,
        *,
        cache: SharedCache | None = None,
        freshness: dict[str, int] | None = None,
    ) -> None:
        self._cache = cache or get_shared_cache()
        self._freshness = freshness or dict(DEFAULT_FRESHNESS_SECONDS)

    @staticmethod
    def _entry_key(user_id: str, service_id: str, query_hash: str) -> str:
        return f"{IntegrationCache.KEY_PREFIX}:u:{user_id}:s:{service_id}:q:{query_hash}"

    @staticmethod
    def _user_prefix(user_id: str) -> str:
        return f"{IntegrationCache.KEY_PREFIX}:u:{user_id}:"

    def freshness_for(self, service_id: str) -> int:
        """Get the freshness window for a service. Defaults
        to 1 hour for unknown services."""
        return self._freshness.get(service_id, 60 * 60)

    def get(
        self,
        user_id: str,
        service_id: str,
        query: str,
    ) -> CachedIntegrationResponse | None:
        """Return the cached response if fresh, else None."""
        key = self._entry_key(
            user_id, service_id, self._hash_query(query)
        )
        entry = self._cache.get(key)
        if entry is None:
            return None
        if not entry.is_fresh():
            return None
        return entry

    def set(
        self,
        user_id: str,
        service_id: str,
        query: str,
        response_text: str,
        *,
        source_data: dict[str, Any] | None = None,
    ) -> CachedIntegrationResponse:
        """Store a response. TTL = min(freshness_for, MAX_FRESHNESS)."""
        query_hash = self._hash_query(query)
        entry = CachedIntegrationResponse(
            user_id=user_id,
            service_id=service_id,
            query_hash=query_hash,
            response_text=response_text,
            fetched_at=time.time(),
            freshness_seconds=self.freshness_for(service_id),
            source_data=source_data or {},
        )
        ttl = min(entry.freshness_seconds, MAX_FRESHNESS_SECONDS)
        self._cache.set(
            self._entry_key(user_id, service_id, query_hash),
            entry,
            ttl_seconds=ttl,
        )
        return entry

    def invalidate(
        self,
        user_id: str,
        service_id: str | None = None,
    ) -> int:
        """Invalidate cache entries for a user. If
        service_id is None, all services for the user."""
        if service_id is None:
            return self._cache.clear(
                prefix=self._user_prefix(user_id)
            )
        # Build a specific prefix
        return self._cache.clear(
            prefix=f"{self._user_prefix(user_id)}s:{service_id}:"
        )

    def stats(self) -> dict[str, Any]:
        """Cache stats for the /api/admin/integration-cache
        endpoint. For in-memory we can count fresh vs stale;
        for Redis we approximate from the backend stats."""
        stats = self._cache.stats()
        stats["freshness"] = dict(self._freshness)
        return stats

    def _hash_query(self, query: str) -> str:
        """SHA-256 of the normalized query."""
        normalized = query.lower().strip()
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

_default_cache: IntegrationCache | None = None


def get_integration_cache() -> IntegrationCache:
    """Return the singleton integration cache for this process.

    v5.4.0: backed by SharedCache (Redis if BUTLER_REDIS_URL
    is set, in-memory otherwise). For multi-instance installs,
    set BUTLER_REDIS_URL and the cache will be shared.
    """
    global _default_cache
    if _default_cache is None:
        _default_cache = IntegrationCache()
    return _default_cache
