#!/usr/bin/env python3
"""Realistic A/B: does Mnemosyne's question-form retrieval help on REAL user speech?

mnemosyne_ab.py used LLM-written questions as queries. That is close to the
text the fact was written from, so BOTH surfaces do well and the comparison
is near-saturated. This script uses the queries a real person actually typed
or spoke — including typos and Whisper errors ("let me a picture of MJ") —
with ground truth taken from the memories that were extracted FROM that turn.

It also audits the memory corpus for near-duplicate facts, because a corpus
of redundant facts caps recall@1 for BOTH surfaces and makes the comparison
uninterpretable if unmeasured.

Run inside the backend container:
  cd /app/backend && PYTHONPATH=. python3 scripts/mnemosyne_ab_real.py
"""
from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

FORMS_PER_MEMORY = 5
OUT_PATH = Path("/app/backend/data/mnemosyne_ab_real_result.json")
NEAR_DUP_THRESHOLD = 0.80

FORM_PROMPT = """A personal assistant is remembering this fact about a user:

"{content}"

Write {k} short questions someone might ask their assistant when they want this fact.
Rules:
- One question per line, {k} lines, no numbering, no commentary.
- Natural phrasing a person would actually type or say out loud.
- Use DIFFERENT words and syntax for the same idea across the lines.
- Keep each question under 15 words.
"""


def cosine(a, b) -> float:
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
            {"id": str(m.id), "content": m.content, "category": m.category}
            for m in mem_rows
        ]

        turn_rows = (
            (await db.execute(select(Turn).where(Turn.user_text.is_not(None)))).scalars().all()
        )
        turns = [
            {"id": str(t.id), "user_text": t.user_text.strip()}
            for t in turn_rows
            if t.user_text and t.user_text.strip()
        ]

    # Ground truth: for each turn, the memories extracted FROM it.
    by_id = {m["id"]: m for m in memories}
    truth: dict[str, list[str]] = {}
    for mem in memories:
        # find the turn that produced it
        pass
    async with AsyncSessionLocal() as db:
        pairs = (
            await db.execute(select(Memory.source_turn_id, Memory.id))
        ).all()
    for source_turn_id, mem_id in pairs:
        if source_turn_id is None:
            continue
        truth.setdefault(str(source_turn_id), []).append(str(mem_id))

    eval_turns = [
        {"id": t["id"], "query": t["user_text"], "gold": truth.get(t["id"], [])}
        for t in turns
        if truth.get(t["id"])
    ]
    eval_turns = [t for t in eval_turns if t["gold"]]

    print("=" * 76)
    print("Mnemosyne question-form A/B — REAL user utterances")
    print("=" * 76)
    print(f"memories in pool : {len(memories)}")
    print(f"evaluated turns  : {len(eval_turns)}  (turns that produced >=1 memory)")

    # ── question forms ─────────────────────────────────────────────────────
    print(f"\n[1/4] generating {FORMS_PER_MEMORY} question forms per memory (local LLM)...")
    t0 = time.time()
    for m in memories:
        try:
            raw = await llm.generate(
                FORM_PROMPT.format(content=m["content"], k=FORMS_PER_MEMORY),
                temperature=0.4,
                max_tokens=200,
            )
        except Exception:  # noqa: BLE001
            raw = ""
        forms = []
        for line in raw.splitlines():
            line = line.strip().lstrip("-*0123456789. ").strip()
            if line.endswith("?") and 8 <= len(line) <= 120:
                forms.append(line)
        m["forms"] = forms[:FORMS_PER_MEMORY]
    print(f"    done in {time.time() - t0:.1f}s")

    # ── embeddings ─────────────────────────────────────────────────────────
    print("\n[2/4] embedding (bge-large, local)...")
    t0 = time.time()
    contents = await llm.embed_batch([m["content"] for m in memories])
    flat_forms, slices = [], []
    for m in memories:
        start = len(flat_forms)
        flat_forms.extend(m["forms"])
        slices.append((start, len(flat_forms)))
    form_vecs = await llm.embed_batch(flat_forms)
    print(f"    {len(contents)} contents + {len(flat_forms)} forms in {time.time() - t0:.1f}s")

    idx_of = {m["id"]: i for i, m in enumerate(memories)}

    # ── EXPERIMENT 1: near-duplicate audit of the memory corpus ───────────
    print("\n[3/4] near-duplicate audit of the memory corpus")
    print("-" * 76)
    dup_pairs = []
    for i in range(len(memories)):
        for j in range(i + 1, len(memories)):
            s = cosine(contents[i], contents[j])
            if s >= NEAR_DUP_THRESHOLD:
                dup_pairs.append((s, i, j))
    dup_pairs.sort(reverse=True)
    involved = {i for _, i, _ in dup_pairs} | {j for _, _, j in dup_pairs}
    print(f"    pairs with cosine >= {NEAR_DUP_THRESHOLD}: {len(dup_pairs)}")
    print(f"    distinct memories involved: {len(involved)} / {len(memories)}")
    for s, i, j in dup_pairs[:12]:
        print(f"    {s:.3f}  '{memories[i]['content'][:52]}'")
        print(f"            '{memories[j]['content'][:52]}'")

    # ── EXPERIMENT 2: retrieval on real utterances ─────────────────────────
    print("\n[4/4] retrieval on real user utterances")
    print("-" * 76)
    hits = {"baseline": {1: 0, 3: 0, 5: 0, 10: 0},
            "mnemosyne": {1: 0, 3: 0, 5: 0, 10: 0},
            "combined": {1: 0, 3: 0, 5: 0, 10: 0}}
    mrr = {"baseline": [], "mnemosyne": [], "combined": []}
    detail = []

    for t in eval_turns:
        qv = await llm.embed(t["query"])
        gold_idx = {idx_of[g] for g in t["gold"] if g in idx_of}
        if not gold_idx:
            continue

        scores = {"baseline": [], "mnemosyne": [], "combined": []}
        for j in range(len(memories)):
            c_sim = cosine(qv, contents[j])
            js, je = slices[j]
            f_sim = max((cosine(qv, form_vecs[k]) for k in range(js, je)), default=-1.0)
            scores["baseline"].append(c_sim)
            scores["mnemosyne"].append(f_sim)
            scores["combined"].append(max(c_sim, f_sim))

        row = {"query": t["query"], "gold": t["gold"], "n_gold": len(gold_idx)}
        for name, sc in scores.items():
            order = sorted(range(len(sc)), key=lambda i: sc[i], reverse=True)
            ranks = [pos + 1 for pos, i in enumerate(order) if i in gold_idx]
            best = min(ranks) if ranks else None
            row[name] = best
            row[f"{name}_top1"] = str(memories[order[0]]["id"]) if order else None
            if best is not None:
                for k in hits[name]:
                    if best <= k:
                        hits[name][k] += 1
                mrr[name].append(1.0 / best)
            else:
                mrr[name].append(0.0)
        detail.append(row)

    n = len(detail)
    print(f"{'surface':<12} {'MRR':>7} {'R@1':>8} {'R@3':>8} {'R@5':>8} {'R@10':>8}")
    print("-" * 76)
    summary = {}
    for name in ("baseline", "mnemosyne", "combined"):
        mm = sum(mrr[name]) / n if n else 0.0
        summary[name] = {
            "mrr": mm,
            "r1": hits[name][1] / n if n else 0.0,
            "r3": hits[name][3] / n if n else 0.0,
            "r5": hits[name][5] / n if n else 0.0,
            "r10": hits[name][10] / n if n else 0.0,
        }
        s = summary[name]
        print(f"{name:<12} {s['mrr']:>7.3f} {s['r1']:>7.1%} {s['r3']:>7.1%} "
              f"{s['r5']:>7.1%} {s['r10']:>7.1%}")

    wins = sum(1 for r in detail if r["mnemosyne"] is not None and r["baseline"] is not None
               and r["mnemosyne"] < r["baseline"])
    losses = sum(1 for r in detail if r["mnemosyne"] is not None and r["baseline"] is not None
                 and r["mnemosyne"] > r["baseline"])
    print("-" * 76)
    print(f"question surface vs baseline: {wins} wins / {losses} losses "
          f"/ {n - wins - losses} ties (of {n} real utterances)")

    print("\n--- per-utterance detail (rank of the gold fact) ---")
    for r in detail:
        b = r["baseline"] if r["baseline"] is not None else "MISS"
        m = r["mnemosyne"] if r["mnemosyne"] is not None else "MISS"
        c = r["combined"] if r["combined"] is not None else "MISS"
        print(f"  content={str(b):>4}  question={str(m):>4}  combined={str(c):>4}   "
              f"q: {r['query'][:56]}")

    # ── EXPERIMENT 3: would deduplicating the corpus help? ────────────────
    print("\n[5/5] dedupe simulation (does collapsing near-duplicate facts help?)")
    print("-" * 76)

    # Union-find over the near-duplicate graph -> clusters of equivalent facts.
    parent = list(range(len(memories)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for _, i, j in dup_pairs:
        union(i, j)

    clusters: dict[int, list[int]] = {}
    for i in range(len(memories)):
        clusters.setdefault(find(i), []).append(i)

    multi = {k: v for k, v in clusters.items() if len(v) > 1}
    print(f"    clusters: {len(clusters)}  (of which {len(multi)} contain >1 fact)")
    for k, members in sorted(multi.items(), key=lambda kv: -len(kv[1])):
        print(f"    cluster of {len(members)}:")
        for m in members:
            print(f"        - {memories[m]['content'][:66]}")

    # A cluster representative is the fact with the highest confidence; it
    # stands in for the whole cluster.
    reps: dict[int, int] = {}
    for root, members in clusters.items():
        reps[root] = max(members, key=lambda i: (memories[i].get("confidence") or 0.0, -i))

    # Gold, expanded to the cluster: any member of the cluster is a correct
    # answer, because the facts are equivalent.
    def cluster_of(idx: int) -> int:
        return find(idx)

    cluster_gold: dict[str, set[int]] = {}
    for t in eval_turns:
        gids = [idx_of[g] for g in t["gold"] if g in idx_of]
        if not gids:
            continue
        roots = {cluster_of(g) for g in gids}
        members = {i for r in roots for i in clusters[r]}
        cluster_gold[t["id"]] = members

    # Re-rank with the deduplicated pool (one representative per cluster).
    dedupe_scores = {"baseline": [], "mnemosyne": [], "combined": []}
    dedupe_strict = {"baseline": [], "mnemosyne": [], "combined": []}
    dedupe_cluster = {"baseline": [], "mnemosyne": [], "combined": []}

    for t in eval_turns:
        qv = await llm.embed(t["query"])
        gids = [idx_of[g] for g in t["gold"] if g in idx_of]
        if not gids:
            continue
        gold_set = set(gids)
        cg = cluster_gold[t["id"]]

        pool = [reps[r] for r in clusters]
        sc = {"baseline": [], "mnemosyne": [], "combined": []}
        for j in pool:
            c_sim = cosine(qv, contents[j])
            js, je = slices[j]
            f_sim = max((cosine(qv, form_vecs[k]) for k in range(js, je)), default=-1.0)
            sc["baseline"].append(c_sim)
            sc["mnemosyne"].append(f_sim)
            sc["combined"].append(max(c_sim, f_sim))

        for name, s in sc.items():
            order = sorted(range(len(s)), key=lambda i: s[i], reverse=True)
            # strict: is the ORIGINAL gold fact still present and where?
            strict_ranks = [pos + 1 for pos, i in enumerate(order) if pool[i] in gold_set]
            dedupe_strict[name].append(
                min(strict_ranks) if strict_ranks else len(pool) + 1
            )
            # cluster: is the top answer a semantically equivalent fact?
            top = pool[order[0]] if order else None
            dedupe_cluster[name].append(1.0 if (top is not None and top in cg) else 0.0)
            # MRR against the cluster
            cl_ranks = [pos + 1 for pos, i in enumerate(order) if pool[i] in cg]
            dedupe_scores[name].append(1.0 / min(cl_ranks) if cl_ranks else 0.0)

    n2 = len(dedupe_scores["baseline"])
    print(f"\n    pool size: {len(memories)} -> {len(clusters)} after dedupe")
    print(f"\n    {'surface':<12} {'MRR':>7} {'R@1':>8} {'R@3':>8} {'R@5':>8}")
    print("    " + "-" * 40)
    dedupe_summary = {}
    for name in ("baseline", "mnemosyne", "combined"):
        mrr = sum(dedupe_scores[name]) / n2 if n2 else 0.0
        r1 = sum(1 for r in dedupe_strict[name] if r <= 1) / n2 if n2 else 0.0
        r3 = sum(1 for r in dedupe_strict[name] if r <= 3) / n2 if n2 else 0.0
        r5 = sum(1 for r in dedupe_strict[name] if r <= 5) / n2 if n2 else 0.0
        dedupe_summary[name] = {"mrr": mrr, "r1": r1, "r3": r3, "r5": r5}
        print(f"    {name:<12} {mrr:>7.3f} {r1:>7.1%} {r3:>7.1%} {r5:>7.1%}")

    # Cluster accuracy BEFORE dedupe, for comparison. A top-1 answer in the
    # gold's cluster is a semantically correct answer even if it is not the
    # exact row the extractor wrote.
    pre_cluster_acc = {"baseline": [], "mnemosyne": [], "combined": []}
    for t, row in zip(eval_turns, detail):
        cg = cluster_gold[t["id"]]
        for name in ("baseline", "mnemosyne", "combined"):
            top = row.get(f"{name}_top1")
            top_idx = next((i for i, m in enumerate(memories) if m["id"] == top), None)
            pre_cluster_acc[name].append(
                1.0 if (top_idx is not None and top_idx in cg) else 0.0
            )

    n3 = len(pre_cluster_acc["baseline"])
    print(f"\n    cluster accuracy BEFORE dedupe (top-1 answer is an equivalent fact):")
    for name in ("baseline", "mnemosyne", "combined"):
        acc = sum(pre_cluster_acc[name]) / n3 if n3 else 0.0
        print(f"      {name:<12} {acc:>6.1%}")

    print(f"\n    cluster accuracy AFTER dedupe:")
    for name in ("baseline", "mnemosyne", "combined"):
        acc = sum(dedupe_cluster[name]) / n2 if n2 else 0.0
        print(f"      {name:<12} {acc:>6.1%}")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps({
        "n_turns": n,
        "n_memories": len(memories),
        "near_dup_threshold": NEAR_DUP_THRESHOLD,
        "near_dup_pairs": len(dup_pairs),
        "near_dup_memories_involved": len(involved),
        "n_clusters": len(clusters),
        "summary": summary,
        "cluster_accuracy_before_dedupe": {
            k: (sum(v) / len(v) if v else 0.0) for k, v in pre_cluster_acc.items()
        },
        "cluster_accuracy_after_dedupe": {
            k: (sum(v) / len(v) if v else 0.0) for k, v in dedupe_cluster.items()
        },
        "dedupe_summary": dedupe_summary,
        "wins": wins, "losses": losses,
        "detail": detail,
        "dup_pairs": [
            {"sim": s, "a": memories[i]["content"], "b": memories[j]["content"]}
            for s, i, j in dup_pairs
        ],
    }, indent=2), encoding="utf-8")
    print(f"\nwrote {OUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
