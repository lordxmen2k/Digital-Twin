"""Report the exact state of the MiniMax account and what to do about it.

The bot's logs say "insufficient balance" (error 1008). This script says
exactly WHY, and whether anything in the code can fix it.

Checks, in order:
  1. Is the key present and does it authenticate? (a valid key returns a
     structured base_resp, an invalid one returns 1004/2049)
  2. Does the Get Voice endpoint work? (it is NOT billed, so it works
     even on an empty account -- and it refreshes the voice catalogue)
  3. What does a real T2A call return?
  4. What does that mean, and what is the remedy?

    cd /app/backend && PYTHONPATH=. python3 scripts/verify_minimax.py
"""
from __future__ import annotations

import asyncio
import json

import httpx

from app.core.config import get_settings
from app.services.voice_out import BALANCE_ERROR_CODES, MINIMAX_GET_VOICE_URL

# What each error code means, and whether the operator or the code can fix it.
MEANINGS = {
    1008: "the account has no API credit",
    2053: "the account's credit is exhausted",
    2067: "the usage limit was reached AND credit auto-consumption is off",
    2057: "this endpoint needs an M Plan Subscription Key, not a pay-as-you-go API key",
    1004: "the API key is wrong or does not match a group",
    2049: "the API key is invalid",
    2013: "the request parameters were rejected",
    2022: "the model does not exist or is not accessible to this account",
    1002: "rate limited",
}

PASS = "PASS"
FAIL = "FAIL"
WARN = "WARN"


def line(status: str, msg: str) -> None:
    print(f"[{status}] {msg}")


async def main() -> int:
    s = get_settings()
    key = s.minimax_api_key

    print("=" * 74)
    print("MiniMax account status")
    print("=" * 74)
    print(f"key present      : {bool(key)}")
    print(f"key prefix       : {key[:12] + '...' if key else '-'}")
    print(f"key length       : {len(key)}")
    print(f"group_id set     : {bool(s.minimax_group_id)}")
    print(f"t2a endpoint     : {s.minimax_t2a_url}")
    print(f"tts model        : {s.minimax_tts_model}")
    print(f"balance cooldown : {s.minimax_balance_cooldown_seconds}s")

    if not key:
        line(FAIL, "no MINIMAX_API_KEY -- the cloud voice cannot be used")
        return 1

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    problems: list[str] = []

    # --- 1. Get Voice: free, and proves the key authenticates -----------
    print()
    line(WARN, "checking the voice catalogue endpoint (not billed)...")
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(
                MINIMAX_GET_VOICE_URL, headers=headers, json={"voice_type": "all"}
            )
        payload = r.json()
        base = payload.get("base_resp") or {}
        voices = payload.get("system_voice") or []
        if base.get("status_code") == 0:
            line(
                PASS,
                f"key authenticates and the catalogue is live -- {len(voices)} system voices",
            )
        else:
            code = base.get("status_code")
            line(FAIL, f"catalogue endpoint returned {code} {base.get('status_msg')}")
            problems.append(f"catalogue: {code} {base.get('status_msg')}")
    except Exception as exc:  # noqa: BLE001
        line(WARN, f"catalogue endpoint unreachable: {type(exc).__name__}: {exc}")

    # --- 2. A real T2A call ---------------------------------------------
    print()
    line(WARN, "making one T2A call to check billing...")
    body = {
        "model": s.minimax_tts_model,
        "text": "Hello, this is a short audio check.",
        "stream": False,
        "voice_setting": {
            "voice_id": s.minimax_tts_default_voice,
            "speed": 1.0,
            "vol": 1.0,
            "pitch": 0,
        },
        "audio_setting": {
            "sample_rate": 32000,
            "bitrate": 128000,
            "format": "mp3",
            "channel": 1,
        },
        "text_normalization_mode": s.minimax_text_normalization_mode,
    }
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(s.minimax_t2a_url, headers=headers, json=body)
        payload = r.json()
        base = payload.get("base_resp") or {}
        code = base.get("status_code", 0)
        msg = base.get("status_msg", "")

        if code == 0:
            audio = (payload.get("data") or {}).get("audio") or ""
            line(PASS, f"TTS works -- {len(audio) // 2} bytes of audio")
        else:
            meaning = MEANINGS.get(code, "unknown")
            line(FAIL, f"TTS failed: {code} {msg} -- {meaning}")
            if code in BALANCE_ERROR_CODES:
                problems.append(f"billing: {code} {msg}")
            else:
                problems.append(f"tts: {code} {msg}")
    except Exception as exc:  # noqa: BLE001
        line(FAIL, f"TTS request failed: {type(exc).__name__}: {exc}")
        problems.append(f"tts request: {exc}")

    # --- 3. Verdict -----------------------------------------------------
    print()
    print("=" * 74)
    if not problems:
        line(PASS, "MiniMax is fully working")
        print("=" * 74)
        return 0

    print("MiniMax is NOT usable right now.")
    for p in problems:
        print(f"  - {p}")
    print()
    print("This is an ACCOUNT issue, not a code issue. Nothing in the app can")
    print("add credit. To fix it:")
    print("  1. Open https://platform.minimax.io/user-center/basic-information")
    print("     (or the Billing page) and add API credit.")
    print("  2. If you are on an M Plan subscription, note that API keys and")
    print("     subscription keys are different: a subscription needs the")
    print("     M Plan Subscription Key (error 2057 says you used the wrong one).")
    print("  3. If the dashboard shows credit but you still get 1008, check that")
    print("     AUTO CONSUMPTION is enabled (error 2067 is exactly that).")
    print()
    print("The app keeps working meanwhile: TTS_PROVIDER=auto falls back to the")
    print("local Kokoro voice, and a circuit breaker stops the doomed requests.")
    print("The cloud voice returns automatically within")
    print(f"  {s.minimax_balance_cooldown_seconds}s of the credit landing.")
    print("=" * 74)
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
