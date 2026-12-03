"""Pick the extraction prompt that actually ships.

Everything measured so far:

  prompt structure + rules wording   -> 6/6 on both models, temp 0.0
  same prompt, temp 0.3              -> 15/18 on the role-play model
  Ollama's structured-output mode     -> not yet tested

Two open questions this probe answers:

  1. Which structural difference fixed the daughter case? The earlier
     probe that failed it used the shipped head ("Extract NEW facts...")
     with the rules BEFORE the output format; the one that passes uses a
     shorter head with the output format first. This runs both plus the
     two hybrids, so the cause is attributed rather than guessed.

  2. Does Ollama's JSON-schema mode (the "format" parameter) make the
     extractor reliable at a higher temperature? It constrains the output
     grammar, so a malformed array cannot be produced at all. If it also
     removes the temperature sensitivity, the extractor becomes safe at
     the shipped temperature.

The case set is deliberately harder than the earlier one: two more
third-party facts (the ones that failed before) and an opinion.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_extraction_ship.py"
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")
UTILITY_MODEL = os.environ.get("UTILITY_MODEL", "qwen2.5:7b-instruct-q4_K_M")
OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")

TODAY = "2026-12-03"
YESTERDAY = "2026-12-02"

# (user_text, min, max, expected event_date or None)
CASES = [
    ("I love pineapple pizza and I'm allergic to shellfish", 2, 3, None),
    ("my daughter's name is Lily, she's 7", 1, 2, None),
    ("my wife Sarah is a nurse", 1, 2, None),
    ("my son Max is in 4th grade", 1, 2, None),
    ("I think AI art is overrated", 1, 2, None),
    ("I moved to Seattle last March", 1, 1, "2026-03-01"),
    ("hey what's up", 0, 0, None),
]

HEAD_SHIPPED = """Extract NEW facts/preferences/opinions about the user from this conversation turn."""

HEAD_SHORT = """Extract facts about the user from this conversation turn."""

RULES = """# Rules:
- Only extract things that are clearly about the user themselves
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new"""

OUTPUT_FORMAT = """# Output format: a JSON array. Each item has exactly four keys:
- "content": the fact, as a short sentence about the user
  (e.g. "User's dog is named Max")
- "category": one of: fact, preference, opinion, story, person, decision, event
- "is_episodic": true only if the fact is about a dated, time-bound event
  (something that happened at a particular time, like moving to a city or
  seeing a band). false for timeless facts.
- "event_date": if is_episodic is true, the date in YYYY-MM-DD form, otherwise
  null. Today is {today}. Resolve dates like this:
    "today" / "just now" / "this morning" -> {today}
    "yesterday" / "last night" -> {yesterday}
    "last <Month>" -> that month of {year}, for example "last March" is
      {march}, NOT an earlier year
    "<N> days ago" -> {today} minus N days
    If the exact day is unknown, use the first day of that month."""

EMPTY = "If there is nothing worth remembering, output an empty array: []"

EXAMPLE = """Output ONLY a JSON array, for example:
[{"content": "User has a dog named Max", "category": "fact", "is_episodic": false, "event_date": null}]"""


def prompt_for(user_text: str, head: str, rules_first: bool) -> str:
    """Build the prompt.

    Note: the JSON example contains literal braces, so nothing here may go
    through str.format() once that text is in the string -- the values are
    concatenated instead.
    """
    fmt = OUTPUT_FORMAT.format(
        today=TODAY, yesterday=YESTERDAY, year="2026", march="2026-03-01"
    )
    parts = [
        head,
        "",
        "# User said:",
        user_text,
        "",
        "# Twin replied (for context, ignore for extraction):",
        "Thanks, noted.",
        "",
        EMPTY,
        "",
    ]
    if rules_first:
        parts += [RULES, "", fmt]
    else:
        parts += [fmt, "", RULES]
    parts += ["", EXAMPLE]
    return "\n".join(parts)


SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "content": {"type": "string"},
            "category": {"type": "string"},
            "is_episodic": {"type": "boolean"},
            "event_date": {"type": ["string", "null"]},
        },
        "required": ["content", "category", "is_episodic", "event_date"],
    },
}

STRUCTURES = {
    "E_shipped_head_rules_first": (HEAD_SHIPPED, True),
    "F_short_head_rules_first": (HEAD_SHORT, True),
    "G_shipped_head_format_first": (HEAD_SHIPPED, False),
    "H_short_head_format_first": (HEAD_SHORT, False),
}


async def chat(
    client: httpx.AsyncClient,
    model: str,
    prompt: str,
    temperature: float,
    use_schema: bool,
) -> tuple[str, float]:
    payload: dict = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": temperature, "num_predict": 400},
    }
    if use_schema:
        payload["format"] = SCHEMA
    t0 = time.monotonic()
    r = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
    r.raise_for_status()
    secs = time.monotonic() - t0
    return r.json().get("message", {}).get("content", ""), secs


def parse(raw: str) -> list[dict] | None:
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip().rstrip("`").strip()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, list) else None


def score(parsed: list[dict] | None, want_min: int, want_max: int, date: str | None) -> bool:
    if parsed is None:
        return False
    n = len(parsed)
    if not (want_min <= n <= want_max):
        return False
    if date:
        return date in [i.get("event_date") for i in parsed]
    return True


async def main() -> int:
    async with httpx.AsyncClient(timeout=300.0) as client:
        print("=" * 78)
        print("STAGE 1 -- attribute the daughter-case fix: 4 structures, RP, temp 0.0")
        print("=" * 78)
        structure_scores: dict[str, float] = {}
        for name, (head, rules_first) in STRUCTURES.items():
            ok = 0
            detail = []
            for user_text, wmin, wmax, date in CASES:
                prompt = prompt_for(user_text, head, rules_first)
                raw, _ = await chat(client, RP_MODEL, prompt, 0.0, False)
                parsed = parse(raw)
                good = score(parsed, wmin, wmax, date)
                ok += 1 if good else 0
                if not good:
                    detail.append(
                        f"{user_text[:28]!r} n={len(parsed) if parsed is not None else 'PARSE-FAIL'}"
                    )
            structure_scores[name] = ok
            print(f"  {name:28} {ok}/{len(CASES)}   {'; '.join(detail)}")
        print(f"  --> {structure_scores}\n")

        best = max(structure_scores, key=lambda k: structure_scores[k])
        head, rules_first = STRUCTURES[best]
        print(f"best structure: {best}\n")

        print("=" * 78)
        print(f"STAGE 2 -- '{best}' with and without JSON-schema mode")
        print("=" * 78)
        for label, model in (("ROLE-PLAY", RP_MODEL), ("UTILITY", UTILITY_MODEL)):
            for use_schema in (False, True):
                for temp in (0.0, 0.3):
                    ok = 0
                    total = 0
                    secs_sum = 0.0
                    for user_text, wmin, wmax, date in CASES:
                        for _ in range(5):
                            prompt = prompt_for(user_text, head, rules_first)
                            raw, secs = await chat(
                                client, model, prompt, temp, use_schema
                            )
                            parsed = parse(raw)
                            ok += 1 if score(parsed, wmin, wmax, date) else 0
                            total += 1
                            secs_sum += secs
                    mode = "schema" if use_schema else "plain "
                    print(
                        f"  {label:10} {model:30} {mode} temp={temp}  "
                        f"{ok}/{total}   avg {secs_sum / total:.2f}s/call"
                    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
