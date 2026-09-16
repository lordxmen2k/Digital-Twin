"""Skill loader (v4.1.0).

Walks `backend/app/skills/` at startup, parses every SKILL.md, validates
the schema, and registers the result in `SKILL_REGISTRY`. The dispatcher
reads from this registry.

Hard rules (enforced here + tested in test_skill_loader.py):
1. The directory must exist (it's created in v4.1.0 even if empty).
2. Every subdirectory with a SKILL.md is loaded.
3. Subdirectories without a SKILL.md are skipped (silent — they're
   not skills, just other assets; e.g. `__pycache__` or `assets/`).
4. Invalid skills cause a FATAL startup error. We do not silently
   skip. A malformed skill in production is a bug to fix, not a
   feature to ignore.
5. The SKILL_REGISTRY is the source of truth at runtime. The DB
   `skills` table is the persistence layer; we sync them at startup.

In v4.1.0, the package is empty — no skills ship yet. The loader
correctly reports 0 skills, and the chat path proceeds identically
to v4.0.0. The first skill directory (`fridge-recipe/`) is added
in v4.3.0.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from app.skills.loader_helpers import (
    SkillSpec,
    SkillValidationError,
    parse_skill_md,
)


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# The in-memory registry (source of truth at runtime)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RegisteredSkill:
    """A skill that's been loaded, validated, and registered.

    Same shape as SkillSpec but with the path that the dispatcher
    can reference. (In v4.1.0 we only have Spec — Registration is
    a future-proofing seam for cases where a skill might have
    additional runtime state.)
    """
    spec: SkillSpec
    # Whether the skill is currently enabled at the master level
    # (per-user enable is checked at dispatch time).
    enabled: bool = True


SKILL_REGISTRY: Final[dict[str, RegisteredSkill]] = {}


def is_loaded(skill_id: str) -> bool:
    return skill_id in SKILL_REGISTRY


def get(skill_id: str) -> RegisteredSkill | None:
    return SKILL_REGISTRY.get(skill_id)


def all_skills() -> list[RegisteredSkill]:
    return list(SKILL_REGISTRY.values())


def all_ids() -> list[str]:
    return sorted(SKILL_REGISTRY.keys())


# ---------------------------------------------------------------------------
# The loader
# ---------------------------------------------------------------------------

# Default location: <backend>/app/skills/. Override via env for tests.
DEFAULT_SKILLS_DIR: Final[Path] = Path(__file__).resolve().parent.parent / "skills"


def skills_dir() -> Path:
    """The skills directory, configurable via TWIN_SKILLS_DIR env var.

    Why configurable: tests can point at a tmp dir with mock skills.
    """
    env = os.environ.get("TWIN_SKILLS_DIR")
    if env:
        return Path(env)
    return DEFAULT_SKILLS_DIR


def load_all(skills_dir: Path | None = None) -> list[SkillSpec]:
    """Load every SKILL.md under `skills_dir`. Idempotent: clears the
    registry first, so calling load_all() twice gives the same result
    (modulo file mtimes).

    Returns the list of successfully loaded SkillSpecs.

    Raises:
        SkillValidationError: if ANY skill is invalid. We do not
            silently skip — a malformed skill is a startup-blocking
            bug. The error message includes the file path and the
            specific failure.
        FileNotFoundError: if the skills directory itself does not
            exist. This is a hard error: the architecture is
            designed to always have the skills/ directory present.
    """
    global SKILL_REGISTRY
    SKILL_REGISTRY = {}  # Idempotent reset

    d = (skills_dir or DEFAULT_SKILLS_DIR).resolve()
    if not d.exists():
        raise FileNotFoundError(
            f"Skills directory does not exist: {d}. "
            "The skills/ package must be present (v4.1.0 architecture)."
        )
    if not d.is_dir():
        raise NotADirectoryError(f"Skills path is not a directory: {d}")

    loaded: list[SkillSpec] = []
    # Sort for deterministic ordering (helps tests + logging)
    for entry in sorted(d.iterdir(), key=lambda e: e.name):
        # Skip non-directories (e.g. __init__.py at the root)
        if not entry.is_dir():
            continue
        # Skip private dirs (starting with `_`) and __pycache__
        if entry.name.startswith("_") or entry.name.startswith("."):
            continue
        md = entry / "SKILL.md"
        if not md.exists():
            # Subdirectory without SKILL.md is not a skill (e.g. assets/).
            # Skip silently — this is the normal case in v4.1.0 where
            # the package is intentionally empty.
            continue
        try:
            spec = parse_skill_md(md)
        except SkillValidationError as e:
            # Re-raise with the file path for actionable errors
            raise SkillValidationError(
                f"Invalid skill at {md}: {e}"
            ) from e
        SKILL_REGISTRY[spec.id] = RegisteredSkill(spec=spec, enabled=True)
        loaded.append(spec)
        logger.info(
            "skill_loaded id=%s version=%s category=%s sensitive=%s "
            "max_cost_usd=%.3f",
            spec.id, spec.version, spec.category, spec.sensitive_domain,
            spec.cost_max(),
        )

    logger.info("skills_loaded count=%d dir=%s", len(loaded), d)
    return loaded


async def sync_to_db(specs: list[SkillSpec], db_session_factory) -> int:
    """Sync loaded specs to the `skills` DB table. Idempotent: updates
    existing rows, inserts new ones, leaves orphaned skills alone
    (deleting a skill row would orphan skill_invocations).

    Returns the count of skills that were inserted or updated.

    Note: in v4.1.0 this is called once at startup, after load_all().
    The DB session factory is passed in (not imported) so tests can
    use a SQLite in-memory session if they want.

    NOTE: Despite the legacy name, this is an async function. It was
    originally a sync function called with the sync `with` statement,
    but the factory passed in (`AsyncSessionLocal`) is an async
    sessionmaker — SQLAlchemy AsyncSession only supports `async with`.
    Calling this with `with ... as session` raised
    `'AsyncSession' object does not support the context manager protocol`.
    The legacy name is kept so existing callers/tests still find it; the
    body is fully async and must be awaited.
    """
    from app.db.models import Skill  # local import: avoid cycle

    if not specs:
        return 0
    n = 0
    async with db_session_factory() as session:
        for spec in specs:
            row = await session.get(Skill, spec.id)
            if row is None:
                row = Skill(
                    id=spec.id,
                    version=spec.version,
                    name=spec.name,
                    description=spec.description,
                    category=spec.category,
                    sensitive_domain=spec.sensitive_domain,
                    requires_user_context=list(spec.requires_user_context),
                    cost_estimate=dict(spec.cost_estimate),
                    skill_md_path=spec.md_path,
                    skill_body=spec.body,
                    enabled=True,
                )
                session.add(row)
            else:
                row.version = spec.version
                row.name = spec.name
                row.description = spec.description
                row.category = spec.category
                row.sensitive_domain = spec.sensitive_domain
                row.requires_user_context = list(spec.requires_user_context)
                row.cost_estimate = dict(spec.cost_estimate)
                row.skill_md_path = spec.md_path
                row.skill_body = spec.body
            n += 1
        await session.commit()
    return n
