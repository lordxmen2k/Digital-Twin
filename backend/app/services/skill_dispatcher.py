"""Skill dispatcher (v4.1.0).

Called on every user turn (between memory retrieval and context build
in the chat orchestrator). Decides ONE of three things:

  1. invoke_skill(skill_id, args)   - the user message clearly matches a skill
  2. ask_user(skill_id)              - a skill might match, ask the user
  3. no_skill                        - no skill matches, chat path proceeds normally

Hard rules (enforced + tested in test_skill_dispatcher.py):
1. The chat path is IDENTICAL to v4.0.0 when no_skill is returned.
   The dispatcher must not slow the common case measurably (target: <30ms).
2. Single-skill guarantee: at most one skill per turn.
3. A skill with sensitive_domain in {money, legal, medical, investment}
   is still selected if it matches; the runner adds the disclaimer.
   (The dispatcher doesn't enforce the disclaimer - that's the runner.)
4. A skill the user has disabled in /settings/skills is NOT selected.
5. A skill the user has force-invoked via /use <id> bypasses matching.
6. Pre-filter: if a skill requires_user_context the user doesn't have,
   the dispatcher can still select it; the runner asks for the missing
   context via the skill's ## Clarify First prompts. We do NOT pre-filter
   at the dispatcher level because that hides the skill from the user
   entirely. (The user can re-enable a skill that needs setup.)
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Final

from app.services.skill_loader import (
    RegisteredSkill,
    SKILL_REGISTRY,
    all_skills,
    is_loaded,
)


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Tunables (overridable per env; sensible defaults for v4.1.0)
# ---------------------------------------------------------------------------

# High confidence: invoke directly
THRESHOLD_INVOKE: Final[float] = 0.70
# Medium: ask the user
THRESHOLD_ASK: Final[float] = 0.50
# Below THRESHOLD_ASK: no_skill


# ---------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------

class DispatchDecisionKind(str, Enum):
    INVOKE = "invoke"
    ASK_USER = "ask_user"
    NO_SKILL = "no_skill"


@dataclass(frozen=True)
class DispatchDecision:
    kind: DispatchDecisionKind
    skill_id: str | None = None
    confidence: float = 0.0
    rationale: str = ""
    # Debug info
    candidates_scored: tuple[tuple[str, float], ...] = ()
    elapsed_ms: float = 0.0


# ---------------------------------------------------------------------------
# Embedding access
# ---------------------------------------------------------------------------

# We use the same embedding model as memory (bge-large via Ollama).
# Importing the function here keeps the dispatcher testable: tests
# can pass a stub embedder.
def _default_embed(text: str) -> list[float]:
    """Embed a single text using the project's LLM client.

    Falls back to a zero vector if embedding fails. The dispatcher
    treats a zero vector as a miss (cosine similarity is 0 for any
    non-zero vector vs zeros).
    """
    try:
        from app.services.llm import OllamaClient  # local import
        from app.core.config import get_settings
        s = get_settings()
        client = OllamaClient()
        # Synchronous embed (the dispatcher is sync). We accept the
        # small overhead because dispatcher is called once per turn,
        # not per skill.
        import asyncio
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # We're in an async context; use run_until_complete on
                # a fresh loop in a thread. (Rare; dispatchers usually
                # are not.)
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as ex:
                    fut = ex.submit(
                        asyncio.run, client.embed(text)
                    )
                    return fut.result(timeout=10)
            return asyncio.run(client.embed(text))
        except RuntimeError:
            return asyncio.run(client.embed(text))
    except Exception as e:
        logger.warning("dispatcher_embed_failed err=%s", e)
        return [0.0] * 1024  # bge-large is 1024-dim; mismatch won't crash


def _cosine(a: list[float], b: list[float]) -> float:
    """Standard cosine similarity. Returns 0.0 for zero vectors."""
    if not a or not b:
        return 0.0
    n = min(len(a), len(b))
    if n == 0:
        return 0.0
    dot = sum(a[i] * b[i] for i in range(n))
    na = sum(a[i] * a[i] for i in range(n)) ** 0.5
    nb = sum(b[i] * b[i] for i in range(n)) ** 0.5
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


# ---------------------------------------------------------------------------
# The dispatcher
# ---------------------------------------------------------------------------

def _user_has_disabled_skill(user_id, skill_id: str) -> bool:
    """Check the per-user preference. Returns True iff the user has
    explicitly disabled this skill.

    The DB is read on every dispatch; we accept the small overhead
    because (a) the dispatcher is the only path that needs this and
    (b) the lookup is indexed.

    If the user has no row in user_skill_preferences for this skill,
    the default is ENABLED (not disabled)."""
    # Lazy import to keep the dispatcher import-light for tests
    try:
        from app.db.models import UserSkillPreference
        from sqlalchemy import select
        from app.db.session import AsyncSessionLocal
        import asyncio
    except Exception:
        return False
    # Synchronous check via a fresh event loop
    async def _check() -> bool:
        async with AsyncSessionLocal() as s:
            r = await s.execute(
                select(UserSkillPreference.enabled).where(
                    UserSkillPreference.user_id == user_id,
                    UserSkillPreference.skill_id == skill_id,
                )
            )
            row = r.first()
            if row is None:
                return False  # default enabled
            return not bool(row[0])
    try:
        return asyncio.run(_check())
    except Exception as e:
        logger.warning("dispatcher_pref_check_failed err=%s", e)
        return False


def dispatch(
    user_message: str,
    user_id=None,
    force_skill_id: str | None = None,
    embed_fn=None,
) -> DispatchDecision:
    """Decide whether to invoke a skill for this turn.

    Args:
        user_message: The user's text. May be empty if this is a
            force-invocation; in that case embed_fn is not called.
        user_id: The authenticated user. Used to check per-user
            preferences. Optional; if None, only the master enabled
            flag is consulted.
        force_skill_id: If set, the dispatcher bypasses the semantic
            match and returns INVOKE for this skill (if it's loaded
            and the user hasn't disabled it). This is the /use
            <skill_id> path.
        embed_fn: Optional embedder. Defaults to Ollama bge-large.
            Tests pass a stub.
    """
    t0 = time.perf_counter()
    if embed_fn is None:
        embed_fn = _default_embed

    # --- Force override path ---
    if force_skill_id:
        rs = SKILL_REGISTRY.get(force_skill_id)
        if rs is None:
            return DispatchDecision(
                kind=DispatchDecisionKind.NO_SKILL,
                rationale=f"force_skill_id={force_skill_id!r} not loaded",
                elapsed_ms=_elapsed_ms(t0),
            )
        if not rs.enabled:
            return DispatchDecision(
                kind=DispatchDecisionKind.NO_SKILL,
                rationale=f"force_skill_id={force_skill_id!r} is master-disabled",
                elapsed_ms=_elapsed_ms(t0),
            )
        if user_id is not None and _user_has_disabled_skill(user_id, force_skill_id):
            return DispatchDecision(
                kind=DispatchDecisionKind.NO_SKILL,
                rationale=f"force_skill_id={force_skill_id!r} is user-disabled",
                elapsed_ms=_elapsed_ms(t0),
            )
        return DispatchDecision(
            kind=DispatchDecisionKind.INVOKE,
            skill_id=force_skill_id,
            confidence=1.0,
            rationale="force override",
            elapsed_ms=_elapsed_ms(t0),
        )

    # --- Normal path: score every enabled skill ---
    skills = [rs for rs in all_skills() if rs.enabled]
    if not skills:
        return DispatchDecision(
            kind=DispatchDecisionKind.NO_SKILL,
            rationale="no skills loaded",
            elapsed_ms=_elapsed_ms(t0),
        )

    if not user_message or not user_message.strip():
        # Empty message with no force override -> no skill
        return DispatchDecision(
            kind=DispatchDecisionKind.NO_SKILL,
            rationale="empty user message",
            elapsed_ms=_elapsed_ms(t0),
        )

    user_vec = embed_fn(user_message)
    if not user_vec or all(v == 0.0 for v in user_vec):
        return DispatchDecision(
            kind=DispatchDecisionKind.NO_SKILL,
            rationale="embedding unavailable",
            elapsed_ms=_elapsed_ms(t0),
        )

    scored: list[tuple[RegisteredSkill, float]] = []
    for rs in skills:
        # Per-user disable check (skipped when user_id is None)
        if user_id is not None and _user_has_disabled_skill(user_id, rs.spec.id):
            continue
        # Embed the skill's description. We use the description only
        # (not the full body) for the matching step (progressive
        # disclosure). The body is loaded by the runner only after
        # selection.
        skill_vec = embed_fn(rs.spec.description)
        score = _cosine(user_vec, skill_vec)
        scored.append((rs, score))

    if not scored:
        return DispatchDecision(
            kind=DispatchDecisionKind.NO_SKILL,
            rationale="all skills disabled for this user",
            elapsed_ms=_elapsed_ms(t0),
        )

    scored.sort(key=lambda x: x[1], reverse=True)
    best_rs, best_score = scored[0]

    if best_score >= THRESHOLD_INVOKE:
        return DispatchDecision(
            kind=DispatchDecisionKind.INVOKE,
            skill_id=best_rs.spec.id,
            confidence=best_score,
            rationale=f"high confidence ({best_score:.3f} >= {THRESHOLD_INVOKE})",
            candidates_scored=tuple((rs.spec.id, s) for rs, s in scored[:5]),
            elapsed_ms=_elapsed_ms(t0),
        )
    if best_score >= THRESHOLD_ASK:
        return DispatchDecision(
            kind=DispatchDecisionKind.ASK_USER,
            skill_id=best_rs.spec.id,
            confidence=best_score,
            rationale=f"medium confidence ({best_score:.3f} in "
                      f"[{THRESHOLD_ASK}, {THRESHOLD_INVOKE}))",
            candidates_scored=tuple((rs.spec.id, s) for rs, s in scored[:5]),
            elapsed_ms=_elapsed_ms(t0),
        )
    return DispatchDecision(
        kind=DispatchDecisionKind.NO_SKILL,
        confidence=best_score,
        rationale=f"low confidence ({best_score:.3f} < {THRESHOLD_ASK})",
        candidates_scored=tuple((rs.spec.id, s) for rs, s in scored[:5]),
        elapsed_ms=_elapsed_ms(t0),
    )


def _elapsed_ms(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000.0
