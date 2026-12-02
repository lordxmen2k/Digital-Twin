#!/usr/bin/env python3
"""Runtime verification for the local Digital Twin stack.

Checks, in order:
  1. TTS voice resolution for the active provider (+ the auto fallback voice)
  2. That a voice can actually be synthesized (MiniMax -> local Kokoro fallback)
  3. That the Whisper model resolves from the on-disk cache (no download)
  4. Reference-photo routing: named character -> costume, casual context -> actor

Run inside the backend container:
  cd /app/backend && PYTHONPATH=. python3 scripts/verify_runtime.py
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


class _Twin:
    """Stand-in for the ORM Twin row (the resolver only reads attributes).

    Mirrors a twin with the Spider-Man persona applied: a male MiniMax
    voice with a matching male local Kokoro fallback. The persona decides
    the character; the fallback has to keep the same gender.
    """

    minimax_voice_id = "English_Comedian"
    minimax_voice_name = "Comedian"
    local_voice_id = "am_puck"
    local_voice_name = "Puck (US, male, quick)"
    current_voice_id = "English_Comedian"
    current_voice_name = "Comedian"


def _gender_of(voice_id: str | None) -> str | None:
    """Gender for a voice id from either provider's catalogue."""
    from app.core.config import get_settings
    from app.services.kokoro_tts import DEFAULT_VOICES as KOKORO_VOICES
    from app.services.minimax_voice_catalogue import MINIMAX_VOICE_GENDER

    if not voice_id:
        return None
    for v in get_settings().curated_voices:
        if v["id"] == voice_id:
            return v.get("gender")
    for v in KOKORO_VOICES:
        if v["id"] == voice_id:
            return v.get("gender")
    return MINIMAX_VOICE_GENDER.get(voice_id)


async def test_voice_resolution() -> None:
    from app.services.tts import (
        DEFAULT_VOICES,
        get_tts,
        resolve_fallback_voice_for_provider,
        resolve_voice_for_provider,
    )

    tts = get_tts()
    check("tts provider is minimax/auto/kokoro", tts.provider in ("minimax", "auto", "kokoro"),
          f"provider={tts.provider}")

    twin = _Twin()
    voice_id, voice_name = resolve_voice_for_provider(twin, tts.provider)
    check("active voice resolves to the persona's voice",
          voice_id == twin.minimax_voice_id,
          f"voice_id={voice_id} name={voice_name}")

    fallback = resolve_fallback_voice_for_provider(twin, tts.provider)
    if tts.provider == "auto":
        check("fallback voice is a valid local Kokoro voice",
              fallback is not None and fallback[:1] in ("a", "b"),
              f"fallback={fallback}")
        check("fallback voice has the same gender as the active voice",
              _gender_of(fallback) == _gender_of(voice_id),
              f"active={voice_id} ({_gender_of(voice_id)}) "
              f"fallback={fallback} ({_gender_of(fallback)})")
    else:
        check("no fallback voice needed for provider", fallback is None, f"fallback={fallback}")

    check("default MiniMax voice is female",
          DEFAULT_VOICES["minimax"][0] == "English_Upbeat_Woman",
          f"default={DEFAULT_VOICES['minimax'][0]}")
    check("default local voice is female",
          DEFAULT_VOICES["kokoro"][0] == "af_heart",
          f"default={DEFAULT_VOICES['kokoro'][0]}")


async def test_synthesis() -> None:
    from app.services.tts import get_tts, resolve_fallback_voice_for_provider

    tts = get_tts()
    twin = _Twin()
    from app.services.tts import resolve_voice_for_provider
    voice_id, _ = resolve_voice_for_provider(twin, tts.provider)
    fallback = resolve_fallback_voice_for_provider(twin, tts.provider)

    t0 = time.time()
    try:
        audio = await tts.synthesize(
            text="Hey, this is a quick voice check.",
            voice_id=voice_id,
            fallback_voice_id=fallback,
        )
        elapsed = time.time() - t0
        check("voice synthesized", len(audio) > 1000, f"{len(audio)} bytes in {elapsed:.1f}s")
        head = audio[:4]
        is_wav = head == b"RIFF"
        is_mp3 = head[:2] == b"\xff\xfb" or head[:3] == b"ID3"
        check("audio is a valid WAV (local Kokoro) or MP3 (MiniMax)", is_wav or is_mp3,
              f"magic={head!r} wav={is_wav} mp3={is_mp3}")
    except Exception as exc:  # noqa: BLE001
        check("voice synthesized", False, f"{type(exc).__name__}: {exc}")


def test_whisper_cache() -> None:
    from app.core.config import get_settings

    s = get_settings()
    cache_dir = Path(s.whisper_cache_dir)
    model = getattr(s, "whisper_model", "base")
    # faster-whisper stores HF snapshots under models--Systran--faster-whisper-<model>
    expected = cache_dir / f"models--Systran--faster-whisper-{model}"
    snap = expected / "snapshots"
    ok = snap.is_dir() and any(snap.iterdir())
    detail = f"expected={expected} exists={expected.is_dir()}"
    if ok:
        detail += f" snapshots={[p.name for p in snap.iterdir()]}"
    check("whisper model present in local cache (no download)", ok, detail)

    t0 = time.time()
    try:
        from faster_whisper import WhisperModel

        WhisperModel(model, device=s.whisper_device, compute_type=s.whisper_compute_type)
        check("whisper model loads from cache", True, f"loaded in {time.time() - t0:.1f}s")
    except Exception as exc:  # noqa: BLE001
        check("whisper model loads from cache", False, f"{type(exc).__name__}: {exc}")


def test_photo_routing() -> None:
    from app.services.reference_photos import (
        REF_PHOTOS_DIR,
        apply_context_override,
        find_character,
        load_random_photo,
    )

    cases = [
        # (user text, persona, expected context, expected slug)
        ("send me a picture of Aunt May", "spider-man", "costume", "marisa_tomei"),
        ("let me see a picture of MJ", "spider-man", "costume", "zendaya"),
        ("send me a picture of Black Panther", "spider-man", "costume", "chadwick_boseman"),
        ("send me a picture of Black Panther at a bar", "spider-man", "actor", "chadwick_boseman"),
        ("show me a photo of Aunt May in street clothes", "spider-man", "actor", "marisa_tomei"),
    ]
    for text, persona, expected_ctx, slug_frag in cases:
        found = find_character(text, persona)
        if not found:
            check(f"route: {text!r}", False, "no character matched")
            continue
        slug, default_ctx = found
        ctx = apply_context_override(text, default_ctx)

        # The resolved context folder must actually hold photos, otherwise
        # load_random_photo silently falls back to the other folder and the
        # routing decision would be untested.
        ctx_dir = REF_PHOTOS_DIR / persona / slug / ctx
        in_ctx = sorted(ctx_dir.glob("*")) if ctx_dir.is_dir() else []

        photo = load_random_photo(slug, ctx, persona)
        ok = ctx == expected_ctx and slug == slug_frag and bool(in_ctx) and photo is not None
        detail = (
            f"slug={slug} (want {slug_frag}) ctx={ctx} (want {expected_ctx}) "
            f"photos_in_ctx={len(in_ctx)} bytes={len(photo[0]) if photo else 0}"
        )
        check(f"route: {text!r}", ok, detail)


def main() -> int:
    print("=" * 72)
    print("Digital Twin — runtime verification")
    print("=" * 72)

    asyncio.run(test_voice_resolution())
    asyncio.run(test_synthesis())
    test_whisper_cache()
    test_photo_routing()

    print("=" * 72)
    failed = [r for r in results if r[0] == FAIL]
    print(f"{len(results) - len(failed)}/{len(results)} checks passed")
    for _, name, detail in failed:
        print(f"  FAILED: {name} — {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
