"""Integration skill cache with freshness (v5.3.0).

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
- Marks the response as "from cache" so the butler can
  tell the user (e.g. "based on what you were listening
  to ~12 min ago")

Hard rules (enforced + tested):
1. Each service has its own freshness window
2. The cache is per-user (not shared)
3. The cache is per-query-hash (different questions =
   different cache entries)
4. The cache is in-memory only (v5.3.0). Multi-user
   Postgres-backed cache is a v5.4+ item
5. The user can force-refresh (the butler tells the user
   "I can check again" if they want a fresh fetch)
6. Cached responses include the fetched_at timestamp
   so the butler can say "12 min ago"
"""
from __future__ import annotations

import hashlib
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Per-service freshness windows in seconds.
# Spotify: taste is slow-changing (30 min)
# Strava: activities are slow (1 hour)
# Notion: pages can change fast (5 min)
# Todoist: tasks can change fast (5 min)
# Pocket: read-later can wait (1 hour)
DEFAULT_FRESHNESS_SECONDS: dict[str, int] = {
    "spotify": 30 * 60,
    "strava": 60 * 60,
    "notion": 5 * 60,
    "todoist": 5 * 60,
    "pocket": 60 * 60,
}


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

    The cache is keyed by (user_id, service_id, query_hash).
    The query_hash is SHA-256 of the user's natural-language
    question (so different questions get different cache
    entries; "what should I listen to" and "what about
    something quieter" don't share a cache entry).
    """

    def __init__(
        self,
        *,
        max_entries: int = 500,
        freshness: dict[str, int] | None = None,
    ) -> None:
        self._cache: OrderedDict[
            tuple[str, str, str], CachedIntegrationResponse
        ] = OrderedDict()
        self._max = max_entries
        self._freshness = freshness or dict(DEFAULT_FRESHNESS_SECONDS)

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
        key = (user_id, service_id, self._hash_query(query))
        cached = self._cache.get(key)
        if cached is None:
            return None
        if not cached.is_fresh():
            return None
        # Move to end (LRU)
        self._cache.move_to_end(key)
        return cached

    def set(
        self,
        user_id: str,
        service_id: str,
        query: str,
        response_text: str,
        *,
        source_data: dict[str, Any] | None = None,
    ) -> CachedIntegrationResponse:
        """Store a response. Evicts LRU if at capacity."""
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
        while len(self._cache) >= self._max:
            self._cache.popitem(last=False)
        self._cache[(user_id, service_id, query_hash)] = entry
        return entry

    def invalidate(
        self,
        user_id: str,
        service_id: str | None = None,
    ) -> int:
        """Invalidate cache entries. If service_id is None,
        all services for the user. Returns the count of
        entries invalidated."""
        count = 0
        keys = list(self._cache.keys())
        for k in keys:
            uid, sid, qh = k
            if uid == user_id and (service_id is None or sid == service_id):
                del self._cache[k]
                count += 1
        return count

    def stats(self) -> dict[str, Any]:
        """Cache stats for the /api/admin/integration-cache endpoint."""
        fresh = 0
        stale = 0
        for entry in self._cache.values():
            if entry.is_fresh():
                fresh += 1
            else:
                stale += 1
        return {
            "size": len(self._cache),
            "fresh": fresh,
            "stale": stale,
            "max_entries": self._max,
            "freshness": dict(self._freshness),
        }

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

    v5.3.0 ships a process-local cache. v5.4+ may add a
    Postgres-backed cache for multi-instance installs.
    """
    global _default_cache
    if _default_cache is None:
        _default_cache = IntegrationCache()
    return _default_cache
