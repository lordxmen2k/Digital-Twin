#!/usr/bin/env python3
"""Check that SearXNG web search actually returns results from the backend."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main() -> int:
    import httpx
    from app.core.config import get_settings

    s = get_settings()
    print(f"searxng_url = {s.searxng_url}")
    async with httpx.AsyncClient(timeout=25) as client:
        r = await client.get(
            s.searxng_url + "/search",
            params={"q": "spider-man", "format": "json"},
        )
        print(f"http={r.status_code} bytes={len(r.text)}")
        try:
            data = r.json()
        except Exception:  # noqa: BLE001
            print(f"not json: {r.text[:200]}")
            return 1
        results = data.get("results", [])
        print(f"results: {len(results)}")
        for x in results[:5]:
            print(f"  - {x.get('title', '')[:70]}")
            print(f"    {x.get('url', '')[:90]}")
        return 0 if results else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
