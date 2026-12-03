"""Final bake-off: which extraction prompt actually ships?

What the last probe established:

  * "my son Max is in 4th grade" -> [] on the role-play model, but P1
    (example name changed), P2 (no example), P3 (no category list) and
    P4 (no rules) each FIX it. Four unrelated single changes, same
    effect -- that is a decision boundary, not a cause. Shipping any one
    of them is shipping luck.

  * "I think AI art is overpriced" -> [] on EVERY json variant. The model
    says why: "The user made a general statement about AI art, but
    didn't share any personal information or experiences." It is judging
    that the statement is not about the user. This one needs the prompt
    to say that an opinion IS a fact about the user.

  * The plain "one fact per line" ask gets both right, because prose is
    what a role-play model is good at. But it invents a fact for small
    talk ("hey what's up"), so it needs an explicit empty sentinel.

So the candidates here each fix a specific measured defect:

  C1  json, example name neutralised, opinions stated to be facts
  C2  C1 without the opinion guidance -- isolates that change
  C3  one fact per line, with an explicit NONE sentinel
  C4  the 7B on the current prompt -- the reference for "how good is good"

Fourteen cases, five repetitions each, on a case set that includes four
third-party facts, three opinions, three dated events and two pieces of
small talk. The example in the prompt uses a DIFFERENT name and a
DIFFERENT opinion from any test case, so the prompt is not fitted to the
test.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_extraction_bakeoff.py"
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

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
    ("my son Leo is in 4th grade", 1, 2, None),
    ("my dog Max is 3 years old", 1, 2, None),
    ("I think AI art is overrated", 1, 2, None),
    ("I think winter is the best season", 1, 2, None),
    ("I hate cilantro", 1, 2, None),
    ("my brother Dan plays guitar", 1, 2, None),
    ("I moved to Seattle last March", 1, 1, "2026-03-01"),
    ("I saw a great band last night at The Fillmore", 1, 1, "2026-12-02"),
    ("hey what's up", 0, 0, None),
    ("lol that's hilarious", 0, 0, None),
]

HEAD = "Extract facts about the user from this conversation turn."

EMPTY = "If there is nothing worth remembering, output an empty array: []"

RULES_PLAIN = """# Rules:
- Only extract things that are clearly about the user themselves
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new"""

RULES_BROAD = """# Rules:
- Extract what the user stated about themselves and their life, including
  their family, their pets, their work and their opinions
- An opinion the user states IS a fact about them -- if the user says they
  think or believe something, record it as their opinion
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new"""

RULES_OPINION = """# Rules:
- Only extract things that are clearly about the user themselves
- An opinion the user states IS a fact about them -- if the user says they
  think or believe something, record it as their opinion
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new"""

DATE_BLOCK = """- "event_date": if is_episodic is true, the date in YYYY-MM-DD form, otherwise
  null. Today is {today}. Resolve dates like this:
    "today" / "just now" / "this morning" -> {today}
    "yesterday" / "last night" -> {yesterday}
    "last <Month>" -> that month of {year}, for example "last March" is
      {march}, NOT an earlier year
    "<N> days ago" -> {today} minus N days
    If the exact day is unknown, use the first day of that month."""

CATEGORIES = (
    '- "category": one of: fact, preference, opinion, story, person, decision, event'
)

EXAMPLE_MAX = """Output ONLY a JSON array, for example:
[{"content": "User has a dog named Max", "category": "fact", "is_episodic": false, "event_date": null}]"""

EXAMPLE_REX = """Output ONLY a JSON array, for example:
[{"content": "User has a dog named Rex", "category": "fact", "is_episodic": false, "event_date": null},
 {"content": "User thinks winter is the best season", "category": "opinion", "is_episodic": false, "event_date": null}]"""


def json_prompt(rules: str, example: str) -> str:
    fmt = "\n".join(
        [
            "# Output format: a JSON array. Each item has exactly four keys:",
            '- "content": the fact, as a short sentence about the user',
            CATEGORIES,
            '- "is_episodic": true only if the fact is about a dated, time-bound event\n'
            "  (something that happened at a particular time, like moving to a city or\n"
            "  seeing a band). false for timeless facts.",
            DATE_BLOCK.format(
                today=TODAY, yesterday=YESTERDAY, year="2026", march="2026-03-01"
            ),
        ]
    )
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
            EMPTY,
            "",
            fmt,
            "",
            rules,
            "",
            example,
        ]
    )


def lines_prompt() -> str:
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
            " 'User'.",
            "",
            "If the user stated nothing worth remembering, output exactly: NONE",
            "",
            "Example:\nUser loves pineapple pizza\nUser is allergic to shellfish",
        ]
    )


CANDIDATES = {
    "C1_broad_opinion": (json_prompt(RULES_BROAD, EXAMPLE_REX), "json"),
    "C2_opinion_only": (json_prompt(RULES_OPINION, EXAMPLE_REX), "json"),
    "C3_lines_sentinel": (lines_prompt(), "lines"),
    "C4_control": (json_prompt(RULES_PLAIN, EXAMPLE_MAX), "json"),
}


async def chat(client: httpx.AsyncClient, model: str, prompt: str) -> str:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": 0.0, "num_predict": 400},
    }
    r = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
    r.raise_for_status()
    return r.json().get("message", {}).get("content", "")


def parse(raw: str, mode: str) -> list[str] | None:
    raw = (raw or "").strip()
    if mode == "lines":
        if raw.upper().startswith("NONE"):
            return []
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        out = []
        for ln in lines:
            if ln.lower().startswith(("user", "the user")):
                out.append(ln)
        return out
    try:
        parsed = json.loads(raw)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(parsed, list):
        return None
    return [i.get("content", "") for i in parsed if isinstance(i, dict)]


async def main() -> int:
    reps = 5
    async with httpx.AsyncClient(timeout=300.0) as client:
        for label, model in (("ROLE-PLAY", RP_MODEL), ("UTILITY", UTILITY_MODEL)):
            print("=" * 92)
            print(f"{label} model={model}   temp=0.0   {reps} reps x {len(CASES)} cases")
            print("=" * 92)
            for name, (template, mode) in CANDIDATES.items():
                per_case: list[str] = []
                total_ok = 0
                total = 0
                date_ok = 0
                date_total = 0
                for user_text, wmin, wmax, date in CASES:
                    hits = 0
                    dates_seen: set[str] = set()
                    for _ in range(reps):
                        prompt = template.replace("{u}", user_text)
                        raw = await chat(client, model, prompt)
                        items = parse(raw, mode)
                        n = len(items) if items is not None else -1
                        good = items is not None and wmin <= n <= wmax
                        if date and good:
                            if date not in str(raw):
                                good = False
                            else:
                                date_ok += 1
                                dates_seen.add(date)
                        if date:
                            date_total += 1
                        total += 1
                        hits += 1 if good else 0
                        total_ok += 1 if good else 0
                    per_case.append(f"{hits}/{reps}")
                print(f"\n  {name}")
                for (user_text, _, _, date), hits in zip(CASES, per_case):
                    flag = "" if hits == str(reps) else "   <-- unstable"
                    print(f"     {hits:>5}  {user_text[:50]:52}{flag}")
                print(
                    f"     TOTAL {total_ok}/{total}"
                    f"   dates {date_ok}/{date_total}"
                )
            print()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
