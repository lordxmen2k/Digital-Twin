"""Fetch the live MiniMax system voice catalogue and save it as JSON.

POST /v1/get_voice with {"voice_type": "all"} returns every system voice
with its id, name, a natural-language DESCRIPTION and its created_time.

Unlike the hardcoded list the app used to ship, this cannot go stale --
and the descriptions are what make it possible to pick a voice that
actually fits a character ("An expressive adult male voice with a British
accent...").

This endpoint does NOT consume credit, so it works even on an account
with no balance.

    cd /app/backend && PYTHONPATH=. python3 scripts/fetch_minimax_voices.py <out.json>
"""
from __future__ import annotations

import json
import sys

import httpx

from app.core.config import get_settings


def main() -> int:
    out_path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/minimax_system_voices.json"
    s = get_settings()

    r = httpx.post(
        "https://api.minimax.io/v1/get_voice",
        headers={
            "Authorization": f"Bearer {s.minimax_api_key}",
            "Content-Type": "application/json",
        },
        json={"voice_type": "all"},
        timeout=60.0,
    )
    payload = r.json()
    base = payload.get("base_resp") or {}
    if base.get("status_code") != 0:
        print(f"get_voice failed: {json.dumps(base)}")
        return 1

    voices = payload.get("system_voice") or []
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(voices, fh, ensure_ascii=False, indent=2)

    print(f"wrote {out_path} — {len(voices)} system voices")
    print(f"voice_slots: {json.dumps(payload.get('voice_slots'))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
