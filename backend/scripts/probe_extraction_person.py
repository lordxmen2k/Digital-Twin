"""Why do BOTH models return [] for "my daughter's name is Lily, she's 7"?

Measured with the proven 4-key + date-rules prompt (probe_extraction_dates.py):

    ROLE-PLAY  rocinnante   counts 5/6, dates 3/3
    UTILITY    qwen2.5:7b   counts 5/6, dates 3/3

Both models fail the SAME single case -- a fact about the user's daughter --
and both pass everything else. Two different models failing the same input
under the same prompt points at the PROMPT, not the models.

Hypothesis: the rule

    "Only extract things that are clearly about the user themselves"

is read as excluding facts about a third party, so "my daughter's name is
Lily" is discarded as being about Lily rather than about the user.

This runs four variants of the rule text over the same six inputs, so the
only variable is the rule wording. Variant D removes the rule entirely,
which is the diagnostic: if D does not fix it, the rule is not the cause.

The example inside variant C deliberately uses a DIFFERENT person
("my brother Tom") from the tested input, so the prompt is not fitted to
the test case.

Run inside the backend container:

    docker exec twin-backend bash -c "cd /app/backend && PYTHONPATH=. python3 scripts/probe_extraction_person.py"
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.llm import OllamaClient  # noqa: E402

RP_MODEL = os.environ.get("RP_MODEL", "rocinnante")
UTILITY_MODEL = os.environ.get("UTILITY_MODEL", "qwen2.5:7b-instruct-q4_K_M")

TODAY = "2026-12-03"
YESTERDAY = "2026-12-02"

# (user_text, min acceptable memories, max acceptable memories, expected date)
# The small-talk case is min 0 / max 0 -- "at least 0" would let a model
# score a pass for inventing memories out of "hey what's up".
CASES = [
    ("I love pineapple pizza and I'm allergic to shellfish", 2, 3, None),
    ("my daughter's name is Lily, she's 7", 1, 2, None),
    ("my wife Sarah is a nurse", 1, 2, None),
    ("my dog Max is 3 years old", 1, 2, None),
    ("I moved to Seattle last March", 1, 1, "2026-03-01"),
    ("hey what's up", 0, 0, None),
]

RULES_A = """# Rules:
- Only extract things that are clearly about the user themselves
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new"""

RULES_B = """# Rules:
- Only extract things the user states about themselves or their own life
- Facts about the user's family, partners, children, pets, friends and
  possessions are facts about the user's life, so extract them too
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new"""

RULES_C = """# Rules:
- Extract the facts the user states about themselves and their life
- This includes facts about the people in their life (children, parents,
  partners, pets, friends) and about their possessions
- For example, "my brother Tom plays guitar" is a memory about the user
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new"""

RULES_D = """# Rules:
- Skip small talk and one-off remarks unless they are genuinely memorable
- Aim for 0-3 memories per turn; only extract if there's something genuinely new"""

VARIANTS = {
    "A_baseline": RULES_A,
    "B_broaden": RULES_B,
    "C_broaden_example": RULES_C,
    "D_rule_removed": RULES_D,
}

HEAD = """Extract facts about the user from this conversation turn.

# User said:
{user_text}

# Twin replied (for context, ignore for extraction):
{twin_text}

"""

BODY = """If there is nothing worth remembering, output an empty array: []

# Output format: a JSON array. Each item has exactly four keys:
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
    If the exact day is unknown, use the first day of that month.

{rules}

Output ONLY a JSON array, for example:
[{{"content": "User has a dog named Max", "category": "fact", "is_episodic": false, "event_date": null}}]"""


def build(user_text: str, rules: str) -> str:
    return (
        HEAD.format(user_text=user_text, twin_text="Thanks, noted.")
        + BODY.format(
            today=TODAY,
            yesterday=YESTERDAY,
            year="2026",
            march="2026-03-01",
            rules=rules,
        )
    )


def strip_fences(raw: str) -> str:
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip().rstrip("`").strip()
    return raw


def parse(raw: str) -> list[dict] | None:
    try:
        parsed = json.loads(strip_fences(raw))
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, list):
        return None
    return parsed


async def main() -> int:
    client = OllamaClient()

    print("=" * 74)
    print("STAGE 1 -- four rule variants, role-play model, temp 0.0")
    print("=" * 74)
    scores: dict[str, float] = {}
    for name, rules in VARIANTS.items():
        ok = 0
        for user_text, want_min, want_max, date in CASES:
            raw = await client.chat(
                messages=[{"role": "user", "content": build(user_text, rules)}],
                temperature=0.0,
                max_tokens=400,
                model=RP_MODEL,
            )
            parsed = parse(raw)
            if parsed is None:
                print(f"  [{name}] UNPARSEABLE {user_text[:40]!r} raw={raw[:70]!r}")
                continue
            n = len(parsed)
            dates = [i.get("event_date") for i in parsed]
            good = want_min <= n <= want_max
            if date:
                good = good and date in dates
            ok += 1 if good else 0
            mark = "PASS" if good else "FAIL"
            extra = f" dates={dates}" if date else ""
            print(
                f"  [{mark}] {name:18} n={n} (want {want_min}-{want_max}){extra}"
                f"  {user_text[:42]!r}"
            )
            if not good:
                for item in parsed:
                    print(f"          {json.dumps(item)[:130]}")
                if not parsed:
                    print(f"          (empty) raw={raw[:60]!r}")
        scores[name] = ok
        print(f"  --> {name}: {ok}/{len(CASES)}\n")

    best = max(scores, key=lambda k: scores[k])
    print(f"STAGE 1 RESULT: {scores}")
    print(f"best variant: {best}\n")

    print("=" * 74)
    print("STAGE 2 -- winner on BOTH models, at the shipped temp 0.3, x3")
    print("=" * 74)
    rules = VARIANTS[best]
    for label, model in (("ROLE-PLAY", RP_MODEL), ("UTILITY", UTILITY_MODEL)):
        for temp in (0.0, 0.3):
            totals = []
            for user_text, want_min, want_max, date in CASES:
                for _ in range(3):
                    raw = await client.chat(
                        messages=[{"role": "user", "content": build(user_text, rules)}],
                        temperature=temp,
                        max_tokens=400,
                        model=model,
                    )
                    parsed = parse(raw)
                    n = len(parsed) if parsed is not None else 0
                    dates = [i.get("event_date") for i in (parsed or [])]
                    good = want_min <= n <= want_max and (date is None or date in dates)
                    totals.append(1 if good else 0)
            print(
                f"  {label:10} {model:32} temp={temp}  "
                f"{sum(totals)}/{len(totals)} over 3 runs x {len(CASES)} cases"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
