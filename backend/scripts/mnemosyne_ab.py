#!/usr/bin/env python3
"""A/B: does Mnemosyne's question-form retrieval beat plain content-embedding?

Mnemosyne's thesis: index each fact by the QUESTIONS it will be asked as,
not by its own terse wording. Its bundled embedder is lexical, so the demo
numbers may be an artifact of that. This harness re-runs the comparison with
the encoder Digital Twin actually ships (bge-large, 1024-dim, semantic).

METHOD — leave-one-out, no leakage:
  For each memory, the local LLM writes K question forms the fact would be
  asked as. Each form in turn is held out as the TEST QUERY:

    baseline  (today)      index = [content]                -> rank by cos(query, content)
    mnemosyne (question)   index = [other forms]             -> rank by max cos(query, form)
    combined  (pragmatic)  index = [content + other forms]   -> rank by max of both

  The held-out form is never in its own memory's index, so the task is not
  trivially solvable.

Everything runs locally: Ollama for the LLM and for bge-large embeddings.
No cloud calls.

Run inside the backend container:
  cd /app/backend && PYTHONPATH=. python3 scripts/mnemosyne_ab.py
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

FORMS_PER_MEMORY = 5
OUT_PATH = Path("/app/backend/data/mnemosyne_ab_result.json")

FORM_PROMPT = """A personal assistant is remembering this fact about a user:

"{content}"

Write {k} short questions someone might ask their assistant when they want this fact.
Rules:
- One question per line, {k} lines, no numbering, no commentary.
- Natural phrasing a person would actually type or say out loud.
- Use DIFFERENT words and syntax for the same idea across the lines.
- Keep each question under 15 words.
"""


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def rank_of(scores: list[float], target_idx: int) -> int:
    """Competition rank of target_idx among scores (1 = best)."""
    target = scores[target_idx]
    better = sum(1 for s in scores if s > target + 1e-12)
    return better + 1


async def generate_forms(llm, content: str, k: int) -> list[str]:
    prompt = FORM_PROMPT.format(content=content, k=k)
    try:
        raw = await llm.generate(prompt, temperature=0.4, max_tokens=200)
    except Exception as exc:  # noqa: BLE001
        print(f"    ! LLM failed: {type(exc).__name__}: {exc}")
        return []
    forms = []
    for line in raw.splitlines():
        line = line.strip()
        line = line.lstrip("-*0123456789. ").strip()
        if line.endswith("?") and 8 <= len(line) <= 120:
            forms.append(line)
    return forms[:k]


async def main() -> int:
    from sqlalchemy import select
    from app.db.models import Memory
    from app.db.session import AsyncSessionLocal
    from app.services.llm import OllamaClient

    llm = OllamaClient()

    async with AsyncSessionLocal() as db:
        stmt = select(Memory).where(Memory.is_deleted == False)  # noqa: E712
        rows = (await db.execute(stmt)).scalars().all()
        memories = [
            {"id": str(m.id), "content": m.content, "category": m.category}
            for m in rows
        ]

    print("=" * 74)
    print("Mnemosyne question-form retrieval — A/B against content-embedding")
    print("=" * 74)
    print(f"memories loaded : {len(memories)}")

    if len(memories) < 5:
        print("not enough memories for a meaningful A/B")
        return 1

    # ── Step 1: question forms (local LLM) ──────────────────────────────────
    print(f"\n[1/4] generating {FORMS_PER_MEMORY} question forms per memory (local LLM)...")
    t0 = time.time()
    for i, mem in enumerate(memories, 1):
        mem["forms"] = await generate_forms(llm, mem["content"], FORMS_PER_MEMORY)
        print(f"    {i:2d}/{len(memories)}  {mem['content'][:52]:<54s} "
              f"forms={len(mem['forms'])}")
    print(f"    done in {time.time() - t0:.1f}s")

    usable = [m for m in memories if len(m["forms"]) >= 2]
    print(f"    memories with >=2 usable forms: {len(usable)}")
    if len(usable) < 3:
        print("not enough usable memories")
        return 1

    # ── Step 2: embeddings (local bge-large) ───────────────────────────────
    print("\n[2/4] embedding contents + question forms (bge-large, local)...")
    t0 = time.time()
    contents = await llm.embed_batch([m["content"] for m in usable])
    all_forms: list[str] = []
    form_slices: list[tuple[int, int]] = []
    for m in usable:
        start = len(all_forms)
        all_forms.extend(m["forms"])
        form_slices.append((start, len(all_forms)))
    form_vecs = await llm.embed_batch(all_forms)
    print(f"    {len(contents)} contents + {len(all_forms)} forms "
          f"in {time.time() - t0:.1f}s ({len(all_forms) + len(contents)} vectors)")

    # ── Step 3: leave-one-out ranking ──────────────────────────────────────
    print("\n[3/4] leave-one-out ranking...")
    surfaces = {"baseline": [], "mnemosyne": [], "combined": []}
    per_query = []

    for idx, m in enumerate(usable):
        fs, fe = form_slices[idx]
        own_forms = usable[idx]["forms"]
        for held in range(len(own_forms)):
            query_text = own_forms[held]
            qv = form_vecs[fs + held]

            base_s, mnem_s, comb_s = [], [], []
            for j in range(len(usable)):
                c_sim = cosine(qv, contents[j])
                base_s.append(c_sim)

                # Forms of memory j, EXCLUDING the held-out form of memory idx
                if j == idx:
                    js, je = form_slices[j]
                    cand = [form_vecs[js + t] for t in range(je - js) if t != held]
                else:
                    js, je = form_slices[j]
                    cand = form_vecs[js:je]
                f_sim = max((cosine(qv, f) for f in cand), default=-1.0)
                mnem_s.append(f_sim)
                comb_s.append(max(c_sim, f_sim))

            r_base = rank_of(base_s, idx)
            r_mnem = rank_of(mnem_s, idx)
            r_comb = rank_of(comb_s, idx)
            for name, r in (("baseline", r_base), ("mnemosyne", r_mnem), ("combined", r_comb)):
                surfaces[name].append(r)
            per_query.append({
                "query": query_text,
                "content": m["content"],
                "baseline_rank": r_base,
                "mnemosyne_rank": r_mnem,
                "combined_rank": r_comb,
            })

    # ── Step 4: report ─────────────────────────────────────────────────────
    n = len(per_query)
    print("\n[4/4] results")
    print("-" * 74)
    print(f"{'surface':<12} {'MRR':>7} {'R@1':>7} {'R@3':>7} {'R@5':>7} {'R@10':>7}")
    print("-" * 74)
    summary = {}
    for name, ranks in surfaces.items():
        mrr = statistics.mean(1.0 / r for r in ranks)
        r1 = statistics.mean(1.0 if r <= 1 else 0.0 for r in ranks)
        r3 = statistics.mean(1.0 if r <= 3 else 0.0 for r in ranks)
        r5 = statistics.mean(1.0 if r <= 5 else 0.0 for r in ranks)
        r10 = statistics.mean(1.0 if r <= 10 else 0.0 for r in ranks)
        summary[name] = {"mrr": mrr, "r1": r1, "r3": r3, "r5": r5, "r10": r10}
        print(f"{name:<12} {mrr:>7.3f} {r1:>7.1%} {r3:>7.1%} {r5:>7.1%} {r10:>7.1%}")

    wins = sum(1 for q in per_query if q["mnemosyne_rank"] < q["baseline_rank"])
    losses = sum(1 for q in per_query if q["mnemosyne_rank"] > q["baseline_rank"])
    ties = n - wins - losses
    print("-" * 74)
    print(f"question-form vs baseline: {wins} wins / {losses} losses / {ties} ties "
          f"(of {n} held-out queries)")

    print("\n--- 8 queries where the question surface helped most ---")
    for q in sorted(per_query, key=lambda x: x["baseline_rank"] - x["mnemosyne_rank"],
                    reverse=True)[:8]:
        print(f"  q: {q['query'][:70]}")
        print(f"     fact: {q['content'][:66]}")
        print(f"     baseline rank {q['baseline_rank']:>3}  ->  question rank "
              f"{q['mnemosyne_rank']:>3}")

    print("\n--- 8 queries where the question surface HURT ---")
    for q in sorted(per_query, key=lambda x: x["mnemosyne_rank"] - x["baseline_rank"],
                    reverse=True)[:8]:
        print(f"  q: {q['query'][:70]}")
        print(f"     fact: {q['content'][:66]}")
        print(f"     baseline rank {q['baseline_rank']:>3}  ->  question rank "
              f"{q['mnemosyne_rank']:>3}")

    cost_note = (
        f"index size per memory: baseline {len(contents)} vectors total; "
        f"question surface {len(all_forms)} vectors for {len(usable)} memories "
        f"(~{FORMS_PER_MEMORY - 1}x more embedding cost per memory)"
    )
    print(f"\ncost: {cost_note}")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps({
        "n_queries": n,
        "n_memories": len(usable),
        "forms_per_memory": FORMS_PER_MEMORY,
        "summary": summary,
        "wins": wins, "losses": losses, "ties": ties,
        "per_query": per_query,
    }, indent=2), encoding="utf-8")
    print(f"\nwrote {OUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
