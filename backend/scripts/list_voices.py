"""List the voice catalogues so persona voice hints can be chosen from
real voice ids (not guesses).

    cd /app/backend && PYTHONPATH=. python3 scripts/list_voices.py
"""
from __future__ import annotations

import json


def main() -> None:
    print("=" * 70)
    print("MiniMax voices")
    print("=" * 70)
    try:
        from app.services.voice_out import TTSService

        voices = TTSService().list_voices()
        print(json.dumps(voices, indent=2))
    except Exception as exc:
        print(f"could not list MiniMax voices: {type(exc).__name__}: {exc}")

    print()
    print("=" * 70)
    print("Local Kokoro voices")
    print("=" * 70)
    from app.services.kokoro_tts import DEFAULT_VOICES as KOKORO_VOICES

    print(json.dumps(KOKORO_VOICES, indent=2))


if __name__ == "__main__":
    main()
