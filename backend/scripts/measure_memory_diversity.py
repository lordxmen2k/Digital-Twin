#!/usr/bin/env python3
"""Measure what the supersede pass actually bought.

The claim being tested: with near-duplicate facts left live, the retriever
spends its top-k budget returning the SAME fact several times, so the
prompt the twin sees carries less new information than it appears to.

For every real user utterance, this script retrieves the top-k memories
twice — once from the full corpus (what the twin saw BEFORE the supersede
pass) and once from the active corpus (what it sees NOW) — and counts how
many DISTINCT facts each set contains.

Run inside the backend container:
  cd /app/backend && PYTHONPATH=. python3 scripts/measure_memory_diversity.py
"""
from __future__ import annotations

import asyncio
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TOP_K = 5


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


async def main() -> int:
    from sqlalchemy import select
    from app.db.models import Memory, Turn
    from app.db.session import AsyncSessionLocal
    from app.services.llm import OllamaClient

    llm = OllamaClient()

    async with AsyncSessionLocal() as db:
        mem_rows = (
            (await db.execute(select(Memory).where(Memory.is_deleted == False))).scalars().all()  # noqa: E712
        )
        memories = [
            {
                "id": str(m.id),
                "content": m.content,
                "embedding": m.embedding,
                "active": m.valid_to is None,
            }
            for m in mem_rows
            if m.embedding is not None
        ]
        turns = (
            (await db.execute(select(Turn).where(Turn.user_text.is_not(None)))).scalars().all()
        )
        queries = [t.user_text.strip() for t in turns if t.user_text and t.user_text.strip()]

    print("=" * 74)
    print("Memory diversity: full corpus (before) vs active corpus (after)")
    print("=" * 74)
    print(f"memories: {len(memories)}  active: {sum(1 for m in memories if m['active'])}  "
          f"superseded: {sum(1 for m in memories if not m['active'])}")
    print(f"queries: {len(queries)}\n")

    # Cluster over the cosine graph, using the same floor the write path
    # uses to PROPOSE candidates. Cluster membership == "the same fact".
    floor = 0.75
    n = len(memories)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(n):
        for j in range(i + 1, n):
            if cosine(memories[i]["embedding"], memories[j]["embedding"]) >= floor:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[rj] = ri
    cluster_of = {}
    for i in range(n):
        cluster_of.setdefault(find(i), []).append(i)

    def distinct_facts(indices: list[int]) -> int:
        return len({find(i) for i in indices})

    def redundancy(indices: list[int]) -> int:
        """How many retrieved items repeat a fact already in the list."""
        return len(indices) - distinct_facts(indices)

    before_div, after_div, before_red, after_red = [], [], [], []
    examples = []

    for q in queries:
        qv = await llm.embed(q)

        def top_k(pool: list[int]) -> list[int]:
            scored = sorted(
                pool, key=lambda i: cosine(qv, memories[i]["embedding"]), reverse=True
            )
            return scored[:TOP_K]

        all_idx = list(range(n))
        active_idx = [i for i in range(n) if memories[i]["active"]]

        b = top_k(all_idx)
        a = top_k(active_idx)

        before_div.append(distinct_facts(b))
        after_div.append(distinct_facts(a))
        before_red.append(redundancy(b))
        after_red.append(redundancy(a))

        if redundancy(b) > 0 and redundancy(a) == 0:
            examples.append((q, b, a))

    m = len(queries)
    print(f"{'metric':<42} {'before':>9} {'after':>9}")
    print("-" * 64)
    print(f"{'distinct facts in the top-' + str(TOP_K):<42} "
          f"{sum(before_div)/m:>9.2f} {sum(after_div)/m:>9.2f}")
    print(f"{'repeated facts in the top-' + str(TOP_K):<42} "
          f"{sum(before_red)/m:>9.2f} {sum(after_red)/m:>9.2f}")
    print(f"{'queries with any repetition':<42} "
          f"{sum(1 for r in before_red if r):>9} {sum(1 for r in after_red if r):>9}")
    print("-" * 64)

    if examples:
        print(f"\n{len(examples)} queries where the supersede pass removed all "
              f"repetition from the retrieved set. Example:")
        q, b, a = examples[0]
        print(f"  query: {q[:70]}")
        print("  BEFORE (top-5) — note the repeated fact:")
        for i in b:
            print(f"    - {memories[i]['content'][:64]}")
        print("  AFTER (top-5) — five different facts:")
        for i in a:
            print(f"    - {memories[i]['content'][:64]}")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
