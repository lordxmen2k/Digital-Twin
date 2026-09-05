"""Local web search via SearXNG (self-hosted metasearch engine)."""
from __future__ import annotations

from dataclasses import dataclass

import httpx
import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    engine: str | None = None


class SearchService:
    """SearXNG client. SearXNG is a self-hosted metasearch engine that
    aggregates results from Google, Bing, DuckDuckGo, Brave, etc.
    """

    def __init__(self):
        s = get_settings()
        self.base_url = s.searxng_url
        self.timeout = s.searxng_timeout

    async def search(
        self,
        query: str,
        max_results: int = 5,
        language: str = "en",
        categories: list[str] | None = None,
    ) -> list[SearchResult]:
        """Run a web search and return results."""
        if categories is None:
            categories = ["general"]

        params = {
            "q": query,
            "format": "json",
            "language": language,
            "categories": ",".join(categories),
            "safesearch": 1,
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                r = await client.get(f"{self.base_url}/search", params=params)
                r.raise_for_status()
                data = r.json()
        except httpx.HTTPError as e:
            logger.error("searxng_search_failed", error=str(e), query=query[:50])
            return []

        results = []
        for item in data.get("results", [])[:max_results]:
            results.append(
                SearchResult(
                    title=item.get("title", ""),
                    url=item.get("url", ""),
                    snippet=item.get("content", ""),
                    engine=item.get("engine"),
                )
            )
        logger.info(
            "searxng_search",
            query=query[:50],
            n_results=len(results),
        )
        return results

    async def search_summary(
        self,
        query: str,
        max_results: int = 3,
    ) -> str:
        """Run a search and return a single concatenated string for LLM context."""
        results = await self.search(query, max_results=max_results)
        if not results:
            return ""
        parts = ["# Web search results:"]
        for i, r in enumerate(results, 1):
            parts.append(f"{i}. {r.title}\n   {r.url}\n   {r.snippet}")
        return "\n".join(parts)

    async def health_check(self) -> bool:
        """Check if SearXNG is reachable."""
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                r = await client.get(self.base_url)
                return r.status_code == 200
        except Exception:
            return False
