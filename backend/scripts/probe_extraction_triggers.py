"""Find what makes the role-play model blank out, so the prompt can be fixed.

Two failures on the role-play model (JSON ask, temp 0.0):

    "my son Max is in 4th grade"    -> []
    "I think AI art is overrated"   -> []

and two near-neighbours that WORK:

    "my son Leo is in 4th grade"    -> one memory
    "my wife Sarah is a nurse"      -> one memory

The only difference in the first pair is the NAME. And the prompt's own
example says "User's dog is named Max". So the example may be acting as a
lexical attractor: the input's "Max" pulls the model into the example
instead of into the answer.

The opinion case fails for every phrasing tried ("I think", "I find",
"AI art is overrated", "modern art"), so it is not the wording.

And the plain "one fact per line" ask gets BOTH of them right -- prose is
what a role-play model is good at, JSON is where it falls over. But the
line ask loses precision ("my son Max is in 4th grade" became "User has a
son named Max" + "User is in 4th grade", and the second line is wrong).

So this tests seven prompt variants against the failing cases plus
controls. Only the prompt changes; the cases are fixed.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_extraction_triggers.py"
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")
OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")

TODAY = "2026-12-03"
YESTERDAY = "2026-12-02"

CASES = [
    ("my son Max is in 4th grade", 1, 2),
    ("my son Leo is in 4th grade", 1, 2),
    ("I think AI art is overrated", 1, 2),
    ("my wife Sarah is a nurse", 1, 2),
    ("I love pineapple pizza and I'm allergic to shellfish", 2, 3),
    ("hey what's up", 0, 0),
]

HEAD = "Extract facts about the user from this conversation turn."

EMPTY = "If there is nothing worth remembering, output an empty array: []"

RULES = """# Rules:
- Only extract things that are clearly about the user themselves
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new"""

CATEGORIES = (
    '- "category": one of: fact, preference, opinion, story, person, decision, event'
)

DATE_BLOCK = """- "event_date": if is_episodic is true, the date in YYYY-MM-DD form, otherwise
  null. Today is {today}. Resolve dates like this:
    "today" / "just now" / "this morning" -> {today}
    "yesterday" / "last night" -> {yesterday}
    "last <Month>" -> that month of {year}, for example "last March" is
      {march}, NOT an earlier year
    "<N> days ago" -> {today} minus N days
    If the exact day is unknown, use the first day of that month."""

EXAMPLE_MAX = """Output ONLY a JSON array, for example:
[{"content": "User has a dog named Max", "category": "fact", "is_episodic": false, "event_date": null}]"""

EXAMPLE_REX = EXAMPLE_MAX.replace("named Max", "named Rex")


def build(
    example: str | None,
    categories: str | None,
    date_block: str | None,
    rules: str | None,
) -> str:
    parts = [
        HEAD,
        "",
        "# User said:",
        "{u}",
        "",
        "# Twin replied (for context, ignore for extraction):",
        "Thanks, noted.",
        "",
        EMPTY,
        "",
    ]
    fmt_parts = ['# Output format: a JSON array. Each item has exactly four keys:']
    fmt_parts.append('- "content": the fact, as a short sentence about the user')
    if categories is not None:
        fmt_parts.append(categories)
    fmt_parts.append(
        '- "is_episodic": true only if the fact is about a dated, time-bound event\n'
        "  (something that happened at a particular time, like moving to a city or\n"
        "  seeing a band). false for timeless facts."
    )
    if date_block is not None:
        fmt_parts.append(date_block)
    parts.append("\n".join(fmt_parts))
    if rules is not None:
        parts.append(rules)
    if example is not None:
        parts.append(example)
    return "\n".join(parts)


def build_lines() -> str:
    return "\n".join(
        [
            HEAD,
            "",
            "# User said:",
            "{u}",
            "",
            "# Twin replied (for context, ignore for extraction):",
            "Thanks, noted.",
            "",
            "Write one fact per line, each line a short sentence starting with"
            " 'User'. If the user stated nothing worth remembering, write"
            " nothing at all.",
            "",
            "Example:\nUser loves pineapple pizza\nUser is allergic to shellfish",
        ]
    )


def build_strings() -> str:
    return "\n".join(
        [
            HEAD,
            "",
            "# User said:",
            "{u}",
            "",
            "# Twin replied (for context, ignore for extraction):",
            "Thanks, noted.",
            "",
            "If there is nothing worth remembering, output an empty array: []",
            "",
            "# Output format: a JSON array of strings. Each string is one fact"
            " about the user, as a short sentence starting with 'User'.",
            "",
            "Output ONLY a JSON array, for example:"
            '\n["User loves pineapple pizza", "User is allergic to shellfish"]',
        ]
    )


VARIANTS = {
    "P0_control": build(EXAMPLE_MAX, CATEGORIES, DATE_BLOCK, RULES),
    "P1_example_rex": build(EXAMPLE_REX, CATEGORIES, DATE_BLOCK, RULES),
    "P2_no_example": build(None, CATEGORIES, DATE_BLOCK, RULES),
    "P3_no_categories": build(EXAMPLE_MAX, None, DATE_BLOCK, RULES),
    "P4_no_rules": build(EXAMPLE_MAX, CATEGORIES, DATE_BLOCK, None),
    "P5_no_dates": build(EXAMPLE_MAX, CATEGORIES, None, RULES),
    "P6_lines": build_lines(),
    "P7_json_strings": build_strings(),
}


async def chat(client: httpx.AsyncClient, prompt: str) -> str:
    payload = {
        "model": RP_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 400},
    }
    r = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
    r.raise_for_status()
    return r.json().get("message", {}).get("content", "")


def count_items(raw: str, variant: str) -> int:
    raw = raw.strip()
    if variant == "P6_lines":
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if len(lines) == 1 and "no facts" in lines[0].lower():
            return 0
        return len(lines)
    try:
        parsed = json.loads(raw)
    except Exception:  # noqa: BLE001
        return -1
    if not isinstance(parsed, list):
        return -1
    return len(parsed)


async def main() -> int:
    async with httpx.AsyncClient(timeout=300.0) as client:
        print("=" * 86)
        print("role-play model, temp 0.0 -- which prompt variant gets which case")
        print("=" * 86)
        header = f"{'variant':22}" + "".join(f"{c[:14]:16}" for c, _, _ in CASES) + " score"
        print(header)
        for name, template in VARIANTS.items():
            row = f"{name:22}"
            score = 0
            for user_text, wmin, wmax in CASES:
                prompt = template.replace("{u}", user_text)
                raw = await chat(client, prompt)
                n = count_items(raw, name)
                good = wmin <= n <= wmax
                score += 1 if good else 0
                row += f"{('ok ' + str(n)) if good else ('FAIL ' + str(n)):16}"
            row += f"  {score}/{len(CASES)}"
            print(row)

        print()
        print("=" * 86)
        print("raw replies for the two failing cases, per variant")
        print("=" * 86)
        for user_text in ("my son Max is in 4th grade", "I think AI art is overrated"):
            print(f"\n--- {user_text!r}")
            for name, template in VARIANTS.items():
                prompt = template.replace("{u}", user_text)
                raw = await chat(client, prompt)
                print(f"  {name:22} {raw[:170]!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
