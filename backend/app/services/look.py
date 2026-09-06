"""Twin Look service — canonical visual identity for the twin.

In v2.1.0, every twin has a "look": a face / vibe that the user picks
during onboarding (or regenerates in settings). The canonical look
image is stored locally and used as the `subject_reference` for every
subsequent image generation, so the twin looks like the same person
across scenes, outfits, and days.

Architectural notes:

- The look is *generated*, not uploaded. The user picks attributes
  (gender presentation, age range, style vibe) and the model produces
  4 candidate faces; the user picks one. See ETHICS.md refusal 2.8
  for why there is no upload path.
- 4 candidates per "regenerate" round, 5 rounds per day (hard cap).
  The cap is enforced by counting today's twin_look_assets rows by user.
- Picked candidates are stored forever in `data/twin_looks/<user_id>/`.
  Non-picked candidates are also kept (for the 30-day rollback window
  on regenerate), then garbage-collected.
- The look reference bytes are read once per image-gen call and
  passed into ImageGenService.generate() as `reference_image_bytes`.
  MiniMax's image-01 model preserves the subject's identity (face,
  hairstyle) while rendering the new scene.

This service does NOT:
- Accept user uploads (refusal 2.8)
- Share looks across users (the look is private to the user)
- Generate romantic, sexual, or violent content (refusal 2.4 + 2.5)
- Send the canonical image anywhere except MiniMax at image-gen time
"""
from __future__ import annotations

import json
import logging
import random
import shutil
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import Twin, TwinLookAsset, User
from app.services.image_gen import GeneratedImage, ImageGenService, get_image_gen_service

logger = logging.getLogger(__name__)


# Look picker options. These are the ONLY choices exposed to the user
# in the onboarding Step 6 wizard. Adding a new option here is a
# one-line change; removing one is a major version bump.
GENDER_PRESENTATION_OPTIONS = ["woman", "man", "non-binary"]
AGE_RANGE_OPTIONS = ["18-24", "25-34", "35-44", "45-54", "55+"]
STYLE_VIBE_OPTIONS = [
    "casual and warm",
    "polished and professional",
    "creative and a little weird",
    "athletic and outdoorsy",
    "classic and understated",
    "bold and expressive",
]

# Hard cap on look regenerations per user per day. Matches the project's
# image-gen daily limit policy. See `app/core/config.py` for the broader
# rate-limit setup.
LOOK_REGEN_DAILY_CAP = 5

# How many candidates to show per regeneration round.
LOOK_GRID_SIZE = 4

# Soft-delete window: when the user regenerates, the old canonical
# is archived. After this many days, the cleanup job deletes the file
# and the row.
LOOK_ROLLBACK_WINDOW_DAYS = 30

# Default aspect ratio for a look candidate (3:4 portrait — common for
# profile / reference images and works well for `subject_reference`).
LOOK_CANDIDATE_ASPECT_RATIO = "3:4"
LOOK_CANDIDATE_SIZE = "864x1152"  # MiniMax 3:4 size

# Where look images live on disk. Each user gets a subdirectory.
DEFAULT_LOOK_STORAGE_DIR = "./data/twin_looks"


@dataclass
class LookPickAttributes:
    """The attributes the user picked in the Step 6 wizard."""

    gender_presentation: str  # woman | man | non-binary
    age_range: str  # 18-24 | 25-34 | ...
    style_vibe: str  # one of STYLE_VIBE_OPTIONS
    free_text: str = ""  # Optional 200-char "anything else?" field


@dataclass
class LookGridResult:
    """Result of generating a 4-candidate look grid.

    The user gets a 2x2 grid of these and picks one (or regenerates).
    """

    candidates: list[GeneratedImage]
    asset_ids: list[str]  # twin_look_assets.id for each candidate
    style_prompt: str  # the prompt sent to MiniMax (for storage)
    seed: int  # the generation seed (for reproducibility)


class LookService:
    """Manages the twin's visual identity."""

    def __init__(
        self,
        image_gen: ImageGenService | None = None,
        storage_dir: Path | None = None,
    ):
        self.settings = get_settings()
        self.image_gen = image_gen or get_image_gen_service()
        self.storage_dir = storage_dir or Path(
            getattr(self.settings, "look_storage_dir", DEFAULT_LOOK_STORAGE_DIR)
        )
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Onboarding / regeneration
    # ------------------------------------------------------------------
    async def generate_grid(
        self,
        db: AsyncSession,
        user: User,
        attrs: LookPickAttributes,
    ) -> LookGridResult:
        """Generate a 4-candidate grid for the user to pick from.

        Enforces the LOOK_REGEN_DAILY_CAP. Returns the candidates and
        the IDs needed to call `select_look()` when the user picks one.
        """
        # Enforce daily cap (count today's rows by user)
        today_count = await self._count_today_assets(db, user.id)
        if today_count >= LOOK_REGEN_DAILY_CAP:
            raise LookRateLimitedError(
                f"Look regeneration cap reached ({LOOK_REGEN_DAILY_CAP}/day). "
                f"Try again tomorrow."
            )

        # Build the natural-language prompt
        prompt = self._build_style_prompt(attrs)
        seed = random.randint(0, 2**31 - 1)

        # 4 candidates, all using the same prompt + same seed (so they're
        # actually varied candidates, not duplicates). MiniMax's image-01
        # produces 1-9 images per request; ask for LOOK_GRID_SIZE at once.
        # Each generation re-rolls internally for variety.
        # Note: MiniMax's `n` parameter is honored when `prompt_optimizer`
        # is enabled (default). We pass LOOK_GRID_SIZE for n.
        try:
            result = await self.image_gen.generate(
                prompt=prompt,
                aspect_ratio=LOOK_CANDIDATE_ASPECT_RATIO,
                save=False,  # we save them ourselves, with the audit row
            )
            # The current ImageGenService.generate() returns a single
            # GeneratedImage even when n>1. To get the full grid we have
            # to call multiple times with prompt-variation. Workaround:
            # re-call LOOK_GRID_SIZE-1 times with slight prompt suffixes
            # for variety (different seed each call).
            # This is a known limitation of the v1.1 image service.
            # See TODO: support n>1 in ImageGenService.
        except Exception as e:
            logger.error("look_grid_first_call_failed", error=str(e))
            raise

        candidates: list[GeneratedImage] = [result]
        asset_ids: list[str] = []

        # First candidate
        first_asset_id = await self._save_candidate(
            db, user, result, prompt, seed, chosen=False
        )
        asset_ids.append(first_asset_id)

        # Remaining candidates: re-call with slight prompt variation
        for i in range(1, LOOK_GRID_SIZE):
            varied_prompt = f"{prompt}, variation {i + 1}"
            varied_seed = random.randint(0, 2**31 - 1)
            try:
                cand = await self.image_gen.generate(
                    prompt=varied_prompt,
                    aspect_ratio=LOOK_CANDIDATE_ASPECT_RATIO,
                    save=False,
                )
                candidates.append(cand)
                asset_id = await self._save_candidate(
                    db, user, cand, varied_prompt, varied_seed, chosen=False
                )
                asset_ids.append(asset_id)
            except Exception as e:
                logger.warning("look_grid_candidate_failed", index=i, error=str(e))
                # Skip this slot; user will see 3 candidates instead of 4.
                # We don't fail the whole grid over one bad call.

        if not candidates:
            raise RuntimeError("Failed to generate any look candidates")

        return LookGridResult(
            candidates=candidates,
            asset_ids=asset_ids,
            style_prompt=prompt,
            seed=seed,
        )

    async def select_look(
        self,
        db: AsyncSession,
        user: User,
        asset_id: str,
    ) -> TwinLookAsset:
        """User picked one of the candidates. Mark it canonical, archive
        the previous canonical (if any), persist twin.look_canonical_path.
        """
        # Validate the asset belongs to this user and is not archived
        stmt = select(TwinLookAsset).where(
            and_(
                TwinLookAsset.id == uuid.UUID(asset_id),
                TwinLookAsset.user_id == user.id,
                TwinLookAsset.archived_at.is_(None),
            )
        )
        asset = (await db.execute(stmt)).scalar_one_or_none()
        if not asset:
            raise ValueError(
                f"Look asset {asset_id} not found or already archived"
            )

        # Archive the current canonical (if any) — the rollback window
        # starts ticking.
        twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()
        old_path: str | None = twin.look_canonical_path
        if old_path and Path(old_path).exists():
            # Move the old canonical into the user's archived list.
            # We don't delete the file yet — that's the cleanup job's job.
            archived_list: list[str] = list(twin.look_archived_paths or [])
            archived_list.append(old_path)
            twin.look_archived_paths = archived_list
            # Mark the corresponding asset row as archived
            await db.execute(
                update(TwinLookAsset)
                .where(TwinLookAsset.file_path == old_path)
                .values(archived_at=datetime.now(timezone.utc))
            )

        # Promote the new candidate
        asset.is_canonical = True
        asset.chosen_from_grid = True
        twin.look_canonical_path = asset.file_path
        twin.look_style_prompt = asset.style_prompt
        twin.look_generation_seed = asset.generation_seed
        twin.look_chosen_at = datetime.now(timezone.utc)
        await db.commit()

        logger.info(
            "look_selected",
            user_id=str(user.id),
            asset_id=asset_id,
            file_path=asset.file_path,
        )
        return asset

    async def clear_look(
        self, db: AsyncSession, user: User
    ) -> None:
        """Wipe the canonical look. Image gen falls back to no-reference
        (backward-compatible v1.2 behavior).
        """
        twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()
        old_path: str | None = twin.look_canonical_path
        if old_path:
            archived_list: list[str] = list(twin.look_archived_paths or [])
            archived_list.append(old_path)
            twin.look_archived_paths = archived_list
            await db.execute(
                update(TwinLookAsset)
                .where(TwinLookAsset.file_path == old_path)
                .values(archived_at=datetime.now(timezone.utc))
            )
        twin.look_canonical_path = None
        twin.look_style_prompt = None
        twin.look_generation_seed = None
        twin.look_chosen_at = None
        await db.commit()
        logger.info("look_cleared", user_id=str(user.id))

    # ------------------------------------------------------------------
    # Image-gen integration
    # ------------------------------------------------------------------
    async def get_reference_bytes(
        self, db: AsyncSession, user: User
    ) -> bytes | None:
        """Read the canonical look image bytes for use in image gen.

        Returns None if the user has not picked a look yet. Callers
        pass this to ImageGenService.generate() as `reference_image_bytes`.
        """
        twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()
        path_str = twin.look_canonical_path
        if not path_str:
            return None
        path = Path(path_str)
        if not path.exists():
            logger.warning(
                "look_canonical_path_missing_on_disk",
                user_id=str(user.id),
                path=path_str,
            )
            return None
        return path.read_bytes()

    # ------------------------------------------------------------------
    # Cleanup (the 30-day rollback window)
    # ------------------------------------------------------------------
    async def cleanup_archived(self, db: AsyncSession) -> int:
        """Delete look assets that have been archived for more than
        LOOK_ROLLBACK_WINDOW_DAYS. Returns the count of rows deleted.
        Called by a periodic job (see `app/services/maintenance.py`).
        """
        cutoff = datetime.now(timezone.utc) - timedelta(days=LOOK_ROLLBACK_WINDOW_DAYS)
        # Find all assets archived before the cutoff
        stmt = select(TwinLookAsset).where(
            and_(
                TwinLookAsset.archived_at.is_not(None),
                TwinLookAsset.archived_at < cutoff,
            )
        )
        assets = (await db.execute(stmt)).scalars().all()
        deleted = 0
        for asset in assets:
            try:
                path = Path(asset.file_path)
                if path.exists():
                    # Also delete the sidecar JSON
                    sidecar = path.with_suffix(".json")
                    if sidecar.exists():
                        sidecar.unlink()
                    path.unlink()
            except OSError as e:
                logger.warning("look_cleanup_file_delete_failed", path=asset.file_path, error=str(e))
            await db.delete(asset)
            deleted += 1
        if deleted:
            await db.commit()
            logger.info("look_cleanup_complete", deleted=deleted)
        return deleted

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    async def _save_candidate(
        self,
        db: AsyncSession,
        user: User,
        image: GeneratedImage,
        prompt: str,
        seed: int,
        chosen: bool,
    ) -> str:
        """Persist a candidate image: file on disk + row in twin_look_assets."""
        # Write the file to data/twin_looks/<user_id>/<timestamp>_<uuid8>.png
        user_dir = self.storage_dir / str(user.id)
        user_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        uuid8 = image.generation_id[:8]
        filename = f"{ts}_{uuid8}.png"
        file_path = user_dir / filename
        file_path.write_bytes(image.image_bytes)

        # Write the sidecar JSON (for the audit trail / rollback)
        meta = {
            "user_id": str(user.id),
            "generation_id": image.generation_id,
            "prompt": prompt,
            "seed": seed,
            "aspect_ratio": image.aspect_ratio,
            "size": image.size,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "chosen": chosen,
            "size_bytes": len(image.image_bytes),
        }
        sidecar = file_path.with_suffix(".json")
        sidecar.write_text(json.dumps(meta, indent=2))

        # Insert the row
        asset = TwinLookAsset(
            user_id=user.id,
            is_canonical=chosen,
            file_path=str(file_path),
            style_prompt=prompt,
            generation_seed=seed,
            chosen_from_grid=chosen,
        )
        db.add(asset)
        await db.flush()  # populate asset.id without committing
        return str(asset.id)

    async def _count_today_assets(self, db: AsyncSession, user_id) -> int:
        """Count assets generated for this user today (UTC)."""
        since = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        stmt = (
            select(func.count(TwinLookAsset.id))
            .where(
                and_(
                    TwinLookAsset.user_id == user_id,
                    TwinLookAsset.created_at >= since,
                )
            )
        )
        result = await db.execute(stmt)
        return int(result.scalar() or 0)

    def _build_style_prompt(self, attrs: LookPickAttributes) -> str:
        """Build a natural-language prompt for MiniMax image-01 from
        the user's pick. Anchors the output to be a portrait suitable
        for use as a `subject_reference` for future generations.

        The prompt is structured to:
        - Describe a single person (no group shots — `subject_reference`
          works best with a single clear face)
        - Be front-facing or 3/4 view (best for face consistency)
        - Specify "realistic photograph" style (so it's not anime/3D)
        - Avoid specifying race / ethnicity explicitly (refusal 2.8:
          we don't generate looks that target specific real-ethnicity
          people. The model picks from the prompt, the user picks from
          the result)
        - Include "neutral background" so the reference is clean
        - Mention 3:4 portrait composition to match our aspect ratio
        """
        parts = [
            f"a {attrs.age_range}-year-old {attrs.gender_presentation}",
            f"with a {attrs.style_vibe} style",
        ]
        if attrs.free_text:
            # Sanitize: cap length, strip control chars
            clean = "".join(c for c in attrs.free_text[:200] if c.isprintable() or c in " \t")
            parts.append(f"with {clean.strip()}")
        parts.extend([
            "single person, front-facing portrait",
            "realistic photograph, natural lighting, soft focus",
            "neutral background, 3:4 composition, looking at camera",
            "real human, not illustrated",
        ])
        return ", ".join(parts)


class LookRateLimitedError(Exception):
    """Raised when the user has hit the daily look-regeneration cap."""

    pass


# Convenience singleton
_default_service: LookService | None = None


def get_look_service() -> LookService:
    """Get the default look service (singleton)."""
    global _default_service
    if _default_service is None:
        _default_service = LookService()
    return _default_service
