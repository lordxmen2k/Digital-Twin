#!/usr/bin/env python3
"""Backfill bi-temporal validity on existing memories.

The supersede path only fires for facts written AFTER the feature landed.
This script applies the same rule to the memories that already exist:
cluster the active facts by cosine similarity, keep one representative per
cluster, and close the validity window on the rest.

Nothing is deleted — the superseded rows stay in the table with their
history intact (valid_from / valid_to / superseded_by), exactly like
Mnemosyne's model. `recall()` and `list_all()` skip them.

Representative selection: highest confidence wins; ties break on the most
recently created fact, because a later statement of the same fact is the
better current one.

Run inside the backend container:
  cd /app/backend && PYTHONPATH=. python3 scripts/backfill_memory_validity.py

Pass --dry-run to report without writing.
"""
from __future__ import annotations

import asyncio
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DRY_RUN = "--dry-run" in sys.argv


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


async def main() -> int:
    from datetime import datetime, timezone

    from sqlalchemy import select
    from app.core.config import get_settings
    from app.db.models import Memory
    from app.db.session import AsyncSessionLocal
    from app.services.llm import OllamaClient
    from app.services.memory_dedupe import (
        CANDIDATE_FLOOR,
        MAX_CANDIDATES,
        cluster_candidates,
        verify_same_fact,
    )

    settings = get_settings()
    threshold = settings.memory_supersede_threshold
    print("=" * 74)
    print("Backfilling memory validity (Mnemosyne supersede)")
    print("=" * 74)
    print(f"candidate floor: {CANDIDATE_FLOOR}   shipping threshold: {threshold}")
    print(f"mode: {'DRY RUN' if DRY_RUN else 'WRITE'}")
    print("(cosine proposes candidate pairs; the local LLM decides each pair)")

    llm = OllamaClient()

    async with AsyncSessionLocal() as db:
        stmt = select(Memory).where(
            Memory.is_deleted == False,  # noqa: E712
            Memory.valid_to.is_(None),
        )
        memories = list((await db.execute(stmt)).scalars().all())

        print(f"\nactive memories to cluster: {len(memories)}")
        if len(memories) < 2:
            print("nothing to do")
            return 0

        # Only memories that HAVE an embedding can be compared.
        with_vec = [m for m in memories if m.embedding is not None]
        without_vec = [m for m in memories if m.embedding is None]
        print(f"  with embedding: {len(with_vec)}   without: {len(without_vec)}")

        # ── Stage 1: cosine PROPOSES candidate pairs ──────────────────────
        pairs: list[tuple[int, int]] = []
        pair_texts: list[tuple[str, str]] = []
        for i in range(len(with_vec)):
            for j in range(i + 1, len(with_vec)):
                s = cosine(with_vec[i].embedding, with_vec[j].embedding)
                if s >= CANDIDATE_FLOOR:
                    pairs.append((i, j))
                    pair_texts.append((with_vec[i].content, with_vec[j].content))
        print(f"\nstage 1 — cosine proposed {len(pairs)} candidate pairs "
              f"(>= {CANDIDATE_FLOOR})")

        # ── Stage 2: the LLM DECIDES each pair ────────────────────────────
        print("stage 2 — asking the local LLM for a verdict on each pair...")
        verdicts = await verify_same_fact(llm, pair_texts)

        edges: list[tuple[int, int]] = []
        same_count = 0
        for (i, j), (text_a, text_b), same in zip(pairs, pair_texts, verdicts):
            if same:
                edges.append((i, j))
                same_count += 1
                print(f"    SAME     {text_a[:46]!r}")
                print(f"             {text_b[:46]!r}")
            else:
                print(f"    different {text_a[:40]!r} | {text_b[:40]!r}")
        print(f"    -> {same_count} of {len(pairs)} pairs are the same fact")

        clusters = cluster_candidates(len(with_vec), edges)
        multi = [c for c in clusters if len(c) > 1]
        print(f"\nclusters: {len(clusters)}  ({len(multi)} with more than one fact)")

        to_supersede = 0
        now = datetime.now(timezone.utc)
        for members in sorted(multi, key=lambda m: -len(m)):
            # Representative: highest confidence, then most recent.
            rep = max(
                members,
                key=lambda i: (
                    with_vec[i].confidence or 0.0,
                    with_vec[i].created_at or now,
                ),
            )
            print(f"\n  cluster of {len(members)} — keeping: "
                  f"{with_vec[rep].content[:64]}")
            for i in members:
                if i == rep:
                    continue
                old = with_vec[i]
                print(f"      superseded: {old.content[:64]}")
                to_supersede += 1
                if not DRY_RUN:
                    old.valid_to = now
                    old.superseded_by = with_vec[rep].id
                    old.updated_at = now

        if DRY_RUN:
            await db.rollback()
            print(f"\nDRY RUN — would supersede {to_supersede} memories.")
        else:
            await db.commit()
            print(f"\nSuperseded {to_supersede} memories.")

        active_before = len(memories)
        active_after = active_before - to_supersede
        print(f"active memories: {active_before} -> {active_after}")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
