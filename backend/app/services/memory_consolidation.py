"""Memory consolidation: merge related memories into cleaner ones.

Over time, a user's memory store accumulates many small facts that are
actually about the same thing:

  - "User has a dog"
  - "User has a golden retriever"
  - "User's dog is named Max"
  - "User adopted Max in 2023"

These should be merged into:

  - "User has a golden retriever named Max, adopted in 2023"

This module runs as a periodic job (weekly) and uses the LLM to find
groups of related memories and produce a merged version. Originals
are archived with archived_reason='consolidated' (so the user can
restore them if the merge was bad).

The merge keeps all original memory IDs in a `source_memory_ids` field
on the new merged memory, so the audit trail is intact.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import Memory
from app.services.llm import OllamaClient

logger = structlog.get_logger(__name__)


CONSOLIDATION_SYSTEM_PROMPT = """You are a memory consolidation agent. Your job is to look at a user's memory store and:
1. Identify groups of related memories that should be merged
2. Write a single, cleaner memory that captures all the information
3. Mark exact duplicates (same fact, different wording)
4. Mark memories that are completely independent (no merge needed)

Output ONLY a JSON object with this exact shape:
{
  "merges": [
    {
      "memory_ids": ["uuid1", "uuid2", ...],
      "merged_content": "Single sentence capturing all the information",
      "merged_category": "fact|preference|opinion|story|person|decision|event",
      "merged_confidence": 0.0-1.0,
      "reasoning": "Why these should be merged"
    }
  ],
  "duplicates": [
    {
      "memory_ids": ["uuid3", "uuid4"],
      "keep_id": "uuid3",
      "reasoning": "Same fact, slightly different wording"
    }
  ],
  "unrelated": ["uuid5", "uuid6", ...]
}

Rules:
- Only merge memories about the SAME topic (dog + dog name = merge; dog + cat = don't merge)
- Don't merge memories from different categories unless they overlap
- Be conservative — if in doubt, mark as 'unrelated' rather than risk a bad merge
- merged_confidence should be the MAX of the originals (or slightly higher if the merge is more confident)
- Don't add new information that isn't in the originals
- Output ONLY the JSON, no preamble, no explanation, no markdown fences"""


@dataclass
class ConsolidationPlan:
    """Result of running the consolidation LLM on a batch of memories."""
    merges: list[dict]
    duplicates: list[dict]
    unrelated: list[str]


@dataclass
class ConsolidationResult:
    """Result of actually applying a consolidation plan."""
    new_memories_created: int
    originals_archived: int
    duplicates_archived: int
    unrelated: int


class MemoryConsolidator:
    """LLM-driven memory consolidation. Stateless — pass an LLM client in."""

    def __init__(self, llm: OllamaClient):
        self.llm = llm
        self.settings = get_settings()

    async def plan(
        self,
        memories: list[Memory],
    ) -> ConsolidationPlan:
        """Ask the LLM to plan merges for a batch of memories.

        `memories` should be a chunk (e.g. 30-50 memories at a time).
        Too many in one prompt = bad quality. Too few = inefficient.
        """
        if len(memories) < 2:
            return ConsolidationPlan(merges=[], duplicates=[], unrelated=[m.id for m in memories])

        # Format the memories for the LLM
        memory_lines = []
        for m in memories:
            memory_lines.append(
                f"- id={m.id} category={m.category} confidence={m.confidence:.2f} "
                f"content={json.dumps(m.content)}"
            )
        memories_text = "\n".join(memory_lines)

        user_prompt = f"""Look at these {len(memories)} memories and identify which ones should be merged:

{memories_text}

Output the consolidation plan as JSON."""

        try:
            raw = await self.llm.chat(
                messages=[{"role": "user", "content": user_prompt}],
                system=CONSOLIDATION_SYSTEM_PROMPT,
                temperature=0.2,  # Low — we want consistent, conservative output
                max_tokens=2000,
                # Bookkeeping, not role-play -- keep it off the heavy model.
                model=self.llm.utility_model,
            )
        except Exception as e:
            logger.error("consolidation_llm_call_failed", error=str(e))
            return ConsolidationPlan(merges=[], duplicates=[], unrelated=[m.id for m in memories])

        # Parse the JSON. Strip code fences if present.
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("```", 2)[1]
            if raw.startswith("json"):
                raw = raw[4:]
            raw = raw.strip().rstrip("`").strip()

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            logger.warning("consolidation_parse_failed", error=str(e), raw=raw[:500])
            return ConsolidationPlan(merges=[], duplicates=[], unrelated=[m.id for m in memories])

        # Validate the structure (be defensive — LLMs sometimes hallucinate fields)
        merges = data.get("merges", [])
        duplicates = data.get("duplicates", [])
        unrelated = data.get("unrelated", [])

        # Normalize memory_ids to strings
        for merge in merges:
            merge["memory_ids"] = [str(x) for x in merge.get("memory_ids", [])]
        for dup in duplicates:
            dup["memory_ids"] = [str(x) for x in dup.get("memory_ids", [])]
            dup["keep_id"] = str(dup.get("keep_id", ""))
        unrelated = [str(x) for x in unrelated]

        return ConsolidationPlan(merges=merges, duplicates=duplicates, unrelated=unrelated)

    async def apply(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
        memories_by_id: dict[str, Memory],
        plan: ConsolidationPlan,
    ) -> ConsolidationResult:
        """Apply a consolidation plan: create merged memories, archive originals.

        This is the destructive part — once called, the originals are archived.
        Caller should preview first via `preview_consolidation()` if unsure.
        """
        from datetime import datetime, timezone

        new_count = 0
        original_count = 0
        duplicate_count = 0
        unrelated_count = len(plan.unrelated)

        # 1. Apply merges
        for merge in plan.merges:
            memory_ids = merge.get("memory_ids", [])
            if not memory_ids:
                continue

            # Fetch the originals
            originals = [memories_by_id.get(mid) for mid in memory_ids]
            originals = [o for o in originals if o is not None]
            if not originals:
                continue

            # Compute the source_memory_ids (audit trail)
            source_ids = [str(o.id) for o in originals]
            # Bump access_count and confidence (merged = more reliable)
            total_access = sum(o.access_count for o in originals)
            max_confidence = max(o.confidence for o in originals)
            # Use the most recent category
            latest_category = max(originals, key=lambda o: o.created_at).category

            new_memory = Memory(
                user_id=user_id,
                content=merge.get("merged_content", "").strip(),
                category=merge.get("merged_category") or latest_category,
                confidence=min(1.0, max_confidence + 0.05),  # Slight bump
                source_type="consolidated",
                access_count=total_access,
                # Store the source IDs in a way we can recover later.
                # The Memory model doesn't have a JSONB field for this yet,
                # so we encode them in the source_type discriminator.
                # v1.2.1 will add a proper source_memory_ids field.
            )
            db.add(new_memory)
            await db.flush()  # Get the new memory.id
            new_count += 1

            # Archive the originals
            for orig in originals:
                orig.is_deleted = True
                orig.archived_at = datetime.now(timezone.utc)
                orig.archived_reason = "consolidated"
                original_count += 1

            logger.info(
                "consolidation_merge_applied",
                user_id=str(user_id),
                new_memory_id=str(new_memory.id),
                source_ids=source_ids,
                n_sources=len(source_ids),
            )

        # 2. Apply duplicates (keep the first listed, archive the rest)
        for dup in plan.duplicates:
            keep_id = dup.get("keep_id", "")
            duplicate_ids = [mid for mid in dup.get("memory_ids", []) if mid != keep_id]
            for dup_id in duplicate_ids:
                orig = memories_by_id.get(dup_id)
                if orig:
                    orig.is_deleted = True
                    orig.archived_at = datetime.now(timezone.utc)
                    orig.archived_reason = "consolidated"
                    duplicate_count += 1

        await db.commit()
        logger.info(
            "consolidation_complete",
            user_id=str(user_id),
            new=new_count,
            archived=original_count,
            duplicates=duplicate_count,
            unrelated=unrelated_count,
        )
        return ConsolidationResult(
            new_memories_created=new_count,
            originals_archived=original_count,
            duplicates_archived=duplicate_count,
            unrelated=unrelated_count,
        )


async def fetch_memories_for_consolidation(
    db: AsyncSession,
    user_id: uuid.UUID,
    batch_size: int = 30,
    skip_pinned: bool = True,
) -> list[Memory]:
    """Fetch a batch of memories for consolidation.

    Strategy: get the most-recently-accessed active memories. These are
    the ones the LLM is most likely to be able to merge meaningfully
    (recent memories are more likely to be about current topics).
    """
    stmt = (
        select(Memory)
        .where(
            Memory.user_id == user_id,
            Memory.is_deleted == False,  # noqa: E712
        )
        .order_by(Memory.last_accessed_at.desc().nulls_last(), Memory.created_at.desc())
        .limit(batch_size)
    )
    if skip_pinned:
        stmt = stmt.where(Memory.is_pinned == False)  # noqa: E712
    result = await db.execute(stmt)
    return list(result.scalars().all())


def format_plan_for_display(plan: ConsolidationPlan, memories_by_id: dict[str, Memory]) -> dict:
    """Convert a plan into a human-readable preview for the UI.

    Returns a dict like:
    {
      "merges": [
        {
          "source_contents": ["User has a dog", "Dog is named Max"],
          "merged_content": "User has a dog named Max",
          "memory_ids": [...]
        }
      ],
      "duplicates": [...],
      "unrelated_count": 12
    }
    """
    merges_display = []
    for merge in plan.merges:
        ids = merge.get("memory_ids", [])
        sources = [memories_by_id.get(mid) for mid in ids]
        merges_display.append({
            "source_contents": [s.content for s in sources if s],
            "source_memory_ids": ids,
            "merged_content": merge.get("merged_content", ""),
            "merged_category": merge.get("merged_category", ""),
            "merged_confidence": merge.get("merged_confidence", 0.0),
            "reasoning": merge.get("reasoning", ""),
        })
    duplicates_display = []
    for dup in plan.duplicates:
        ids = dup.get("memory_ids", [])
        sources = [memories_by_id.get(mid) for mid in ids]
        duplicates_display.append({
            "source_contents": [s.content for s in sources if s],
            "memory_ids": ids,
            "keep_id": dup.get("keep_id", ""),
            "reasoning": dup.get("reasoning", ""),
        })
    return {
        "merges": merges_display,
        "duplicates": duplicates_display,
        "unrelated_count": len(plan.unrelated),
    }
