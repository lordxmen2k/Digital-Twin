"""Deduplication verdicts for memories — cosine proposes, the LLM disposes.

Why not just use a similarity threshold?

Measured on the real corpus (27 memories, bge-large):
  0.919  "User values the emotional connection in a romantic setting"
      vs "User values romantic ambiance and connection in a date"    SAME FACT
  0.887  "User likes Michael Jackson (MJ)"
      vs "User likes pictures of MJ"                                  SAME FACT
  0.854  "User is quiet sometimes and not into crazy situations."
      vs "User prefers to avoid intense situations and stay out of harm."  SAME TOPIC
  0.804  "User likes pictures of MJ"
      vs "User likes funny images"                                    DIFFERENT FACTS

A single threshold cannot separate these: at 0.80 the last pair merges (the
bot would forget that the user likes funny images, because the MJ fact
"replaced" it), and at 0.85 the true duplicate pairs that sit at 0.814-0.837
are missed and the corpus keeps several live copies of the same preference.

So: cosine similarity PROPOSES candidate pairs (cheap, recall-oriented),
and the local LLM DECIDES whether each pair is really the same fact
(precise, semantics-aware). One LLM call per batch of pairs.

The LLM runs locally (Ollama), so this costs no API budget and keeps the
"all models run locally" property.
"""
from __future__ import annotations

import json
import re
from typing import Sequence

import structlog

logger = structlog.get_logger(__name__)

# Cosine floor for PROPOSING a candidate pair. Deliberately generous —
# recall matters more than precision here, because the LLM does the
# precision work. The false pair above sits at 0.804, so the floor must
# be below it for the LLM to ever see (and correctly reject) it.
CANDIDATE_FLOOR = 0.75

# How many candidates to consider per memory.
MAX_CANDIDATES = 5

_VERDICT_PROMPT = """You are checking whether two notes about the same person are duplicates.

Note A: "{a}"
Note B: "{b}"

The notes are DUPLICATES if an assistant reading either one would give the user the SAME guidance.
- Wording may differ completely.
- One may be more detailed than the other — that is fine.
- They must not be about two different subjects, and one must not add a fact the other lacks.

Examples:
- A: "User likes pizza" / B: "User enjoys pizza on fridays" -> duplicates
- A: "User values romantic connection on dates" / B: "User prefers an intimate, sensual date night" -> duplicates
- A: "User is quiet and avoids intense situations" / B: "User prefers to stay out of harm" -> duplicates
- A: "User likes pictures of MJ" / B: "User likes funny images" -> NOT duplicates
- A: "User's oven runs at 220" / B: "User's oven runs at 230" -> NOT duplicates
- A: "User likes Michael Jackson" / B: "User likes pictures of MJ" -> NOT duplicates

Reply with exactly one word: duplicates or different.
"""


async def verify_same_fact(
    llm,
    pairs: Sequence[tuple[str, str]],
) -> list[bool]:
    """Decide whether each (a, b) pair states the same fact.

    Args:
        llm: an OllamaClient-like object with .chat(messages=..., temperature=..., max_tokens=...)
        pairs: (text_a, text_b) pairs to judge

    Returns:
        One bool per pair, in the same order. True = same fact.
    """
    if not pairs:
        return []

    verdicts: list[bool] = []
    # One call per pair keeps the prompt simple and the answer unambiguous.
    # Batching would be faster but much easier for a 7B model to get wrong.
    for a, b in pairs:
        try:
            raw = await llm.chat(
                messages=[{"role": "user", "content": _VERDICT_PROMPT.format(a=a, b=b)}],
                temperature=0.0,
                max_tokens=8,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("memory_dedupe_verdict_failed", error=str(exc))
            # Fall back to "different" — never silently merge on a failed check.
            verdicts.append(False)
            continue

        answer = (raw or "").strip().lower()
        # Accept "duplicates", "same", "yes", "true".
        same = bool(re.match(r"^(duplicates|same|yes|true)\b", answer))
        verdicts.append(same)

    return verdicts


def cluster_candidates(
    n_items: int,
    edges: Sequence[tuple[int, int]],
) -> list[list[int]]:
    """Group items into clusters over a graph of verified edges.

    Transitive by design: if A is the same fact as B and B is the same fact
    as C, then A, B and C are all the same fact — even if A and C are not
    close enough to be proposed to each other directly.
    """
    parent = list(range(n_items))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for a, b in edges:
        union(a, b)

    clusters: dict[int, list[int]] = {}
    for i in range(n_items):
        clusters.setdefault(find(i), []).append(i)
    return list(clusters.values())


def parse_json_list(raw: str) -> list[str]:
    """Best-effort parse of a JSON list from an LLM response."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"```$", "", text).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return []
    return [str(x) for x in parsed] if isinstance(parsed, list) else []
