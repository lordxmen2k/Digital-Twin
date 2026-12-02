"""Regenerate the MiniMax voice catalogue module from live API data.

Source: POST /v1/get_voice with {"voice_type": "all"} -- returns every
system voice with its id, name and a natural-language DESCRIPTION. The
descriptions are what make gender and character-fit decidable instead of
guessed from a display name.

That endpoint does not consume credit, so this can be re-run any time.

    cd /app/backend && PYTHONPATH=. python3 scripts/fetch_minimax_voices.py /tmp/v.json
    python3 scripts/gen_voice_catalogue.py /tmp/v.json app/services/minimax_voice_catalogue.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# Phrases in the description that state a gender outright.
MALE_PHRASES = (
    " male voice",
    " male,",
    "male comedian",
    "male storyteller",
    "male leader",
    "male debator",
    "male warrior",
    "adult male",
    "young adult male",
    "middle-aged male",
    "senior male",
    "man with",
)
FEMALE_PHRASES = (
    " female voice",
    " female,",
    "female narrator",
    "female youth",
    "adult female",
    "young adult female",
    "middle-aged female",
    "female girl",
    "queen",
    "lady",
)

# Display-name fallbacks for voices with an empty description.
NAME_FALLBACK_MALE = ("man", "gentleman", "bloke", "boy", "guy", "male")
NAME_FALLBACK_FEMALE = ("woman", "lady", "girl", "female", "queen")


def classify(description: str, name: str) -> str | None:
    """Gender for a voice, or None when the source does not state one."""
    desc = (description or "").lower()
    for phrase in FEMALE_PHRASES:
        if phrase in desc:
            return "female"
    for phrase in MALE_PHRASES:
        if phrase in desc:
            return "male"

    lowered = name.lower()
    for marker in NAME_FALLBACK_FEMALE:
        if marker in lowered:
            return "female"
    for marker in NAME_FALLBACK_MALE:
        if marker in lowered:
            return "male"
    return None


def main() -> int:
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2])

    voices = json.loads(src.read_text(encoding="utf-8"))

    lines = [
        '"""MiniMax system voice catalogue.',
        "",
        "Every system voice id with its display name, description and -- where",
        "the source states one -- its gender. Generated from the live",
        "Get Voice API, which does not consume credit, so this can be",
        "regenerated whenever the catalogue changes upstream.",
        "",
        "Regenerate with backend/scripts/gen_voice_catalogue.py.",
        '"""',
        "from __future__ import annotations",
        "",
        "from typing import Final",
        "",
        "# voice_id -> display name",
        "MINIMAX_SYSTEM_VOICES: Final[dict[str, str]] = {",
    ]
    for v in sorted(voices, key=lambda x: x["voice_id"]):
        # json.dumps gives a valid Python string literal AND escapes the
        # embedded quotes some descriptions contain.
        lines.append(f"    {json.dumps(v['voice_id'])}: {json.dumps(v['voice_name'])},")
    lines.append("}")
    lines.append("")

    lines.append("# voice_id -> description")
    lines.append("MINIMAX_VOICE_DESCRIPTIONS: Final[dict[str, str]] = {")
    for v in sorted(voices, key=lambda x: x["voice_id"]):
        desc = " ".join(v.get("description") or []).strip()
        lines.append(f"    {json.dumps(v['voice_id'])}: {json.dumps(desc)},")
    lines.append("}")
    lines.append("")

    lines.append("# voice_id -> 'male' | 'female' (only where the source states one)")
    lines.append("MINIMAX_VOICE_GENDER: Final[dict[str, str]] = {")
    gendered = 0
    for v in sorted(voices, key=lambda x: x["voice_id"]):
        desc = " ".join(v.get("description") or []).strip()
        gender = classify(desc, v["voice_name"])
        if gender:
            lines.append(f"    {json.dumps(v['voice_id'])}: {json.dumps(gender)},")
            gendered += 1
    lines.append("}")
    lines.append("")
    lines.append("")
    lines.append("def english_voices() -> dict[str, str]:")
    lines.append('    """The English subset of the catalogue."""')
    lines.append("    return {")
    lines.append("        vid: name for vid, name in MINIMAX_SYSTEM_VOICES.items()")
    lines.append('        if vid.startswith("English_")')
    lines.append("    }")
    lines.append("")

    dst.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {dst} — {len(voices)} voices, {gendered} with a stated gender")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
