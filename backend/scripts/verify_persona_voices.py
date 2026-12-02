"""Verify that EVERY persona preset can actually speak.

A persona preset carries two voice ids: the MiniMax voice (primary in
auto mode) and the local Kokoro fallback (what actually speaks when
MiniMax is unavailable). A wrong id only shows up at synthesis time, in
the middle of a conversation, as "the bot went quiet".

So this synthesizes a short sample with every preset's local voice and
checks the audio is real. The MiniMax ids are checked against the
catalogue (no network needed, and the account may have no credit).

    cd /app/backend && PYTHONPATH=. python3 scripts/verify_persona_voices.py
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PASS = "PASS"
FAIL = "FAIL"
results: list[tuple[str, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((PASS if ok else FAIL, name, detail))
    print(f"[{PASS if ok else FAIL}] {name}" + (f" — {detail}" if detail else ""))
    return ok


def _gender(voice_id: str, curated: list[dict], local: list[dict]) -> str | None:
    """Gender for a voice id, from whichever catalogue owns it."""
    from app.services.minimax_voice_catalogue import MINIMAX_VOICE_GENDER

    for v in curated:
        if v["id"] == voice_id:
            return v.get("gender")
    for v in local:
        if v["id"] == voice_id:
            return v.get("gender")
    return MINIMAX_VOICE_GENDER.get(voice_id)


async def main() -> int:
    from app.core.config import get_settings
    from app.services.kokoro_tts import DEFAULT_VOICES as KOKORO_VOICES
    from app.services.kokoro_tts import get_kokoro_tts
    from app.services.persona_presets import PERSONA_PRESETS
    from app.services.tts import get_tts

    curated = get_settings().curated_voices
    kokoro = get_kokoro_tts()
    tts = get_tts()

    print("=" * 72)
    print(f"Persona voice verification (TTS provider: {tts.provider})")
    print("=" * 72)

    failures = 0
    checked = 0

    for slug, preset in PERSONA_PRESETS.items():
        mini = preset.get("voice_hint")
        local = preset.get("local_voice_hint")
        if mini is None:
            print(f"[SKIP] {slug}: no voice hint")
            continue

        checked += 1
        mini_gender = _gender(mini, curated, KOKORO_VOICES)
        local_gender = _gender(local, curated, KOKORO_VOICES) if local else None

        ok_ids = mini_gender is not None and local_gender is not None
        ok_match = mini_gender == local_gender
        if not (ok_ids and ok_match):
            print(
                f"[FAIL] {slug}: ids valid={ok_ids} gender match={ok_match} "
                f"(minimax={mini}/{mini_gender} local={local}/{local_gender})"
            )
            failures += 1
            continue

        # Actually synthesize with the fallback voice: that is the one that
        # speaks right now (MiniMax has no credit), and a bad id would only
        # surface here.
        t0 = time.time()
        try:
            audio = await kokoro.synthesize("Ready when you are, mate.", local)
            elapsed = time.time() - t0
            is_wav = audio[:4] == b"RIFF"
            ok = len(audio) > 1000 and is_wav
            print(
                f"[{PASS if ok else FAIL}] {slug}: minimax={mini} ({mini_gender}) "
                f"local={local} ({local_gender}) -> {len(audio)} bytes in {elapsed:.1f}s"
            )
            if not ok:
                failures += 1
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] {slug}: local synthesis raised {type(exc).__name__}: {exc}")
            failures += 1

    total = checked
    print("=" * 72)
    if failures:
        print(f"{failures} of {total} persona voice checks FAILED")
    else:
        print(f"{total}/{total} persona voice checks passed")
    print("=" * 72)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
