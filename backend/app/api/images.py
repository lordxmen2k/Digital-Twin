"""Images API: list generated images, get one, delete.

The bot auto-saves every image the twin generates. Users can browse
their gallery in the web app, view full-res, re-download, or delete.
"""
from __future__ import annotations

import uuid
from pathlib import Path

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.core.config import get_settings
from app.db.models import GeneratedImage, User
from app.db.session import get_db

logger = structlog.get_logger(__name__)
router = APIRouter()


# ----- Schemas -----

class GeneratedImageSummary(BaseModel):
    id: str
    prompt: str
    user_request: str | None
    aspect_ratio: str
    size: str
    file_path: str
    reference_image_path: str | None
    generation_duration_ms: int | None
    created_at: str
    # For the gallery, expose a relative URL to fetch the image bytes
    download_url: str


class GeneratedImageListResponse(BaseModel):
    total: int
    images: list[GeneratedImageSummary]


# ----- Endpoints -----

@router.get("", response_model=GeneratedImageListResponse)
async def list_generated_images(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """List all images the twin has generated for the current user, newest first."""
    from sqlalchemy import func

    count_stmt = select(func.count(GeneratedImage.id)).where(
        GeneratedImage.user_id == user.id
    )
    total = (await db.execute(count_stmt)).scalar() or 0

    stmt = (
        select(GeneratedImage)
        .where(GeneratedImage.user_id == user.id)
        .order_by(GeneratedImage.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(stmt)
    images = list(result.scalars().all())

    return GeneratedImageListResponse(
        total=total,
        images=[
            GeneratedImageSummary(
                id=str(img.id),
                prompt=img.prompt,
                user_request=img.user_request,
                aspect_ratio=img.aspect_ratio,
                size=img.size,
                file_path=img.file_path,
                reference_image_path=img.reference_image_path,
                generation_duration_ms=img.generation_duration_ms,
                created_at=img.created_at.isoformat(),
                download_url=f"/api/images/{img.id}/file",
            )
            for img in images
        ],
    )


@router.get("/{image_id}/file")
async def get_image_file(
    image_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Stream the actual PNG bytes for a generated image.

    Authentication is required so users can only see their own images.
    """
    stmt = select(GeneratedImage).where(
        GeneratedImage.id == image_id,
        GeneratedImage.user_id == user.id,
    )
    img = (await db.execute(stmt)).scalar_one_or_none()
    if not img:
        raise HTTPException(404, "Image not found")

    file_path = Path(img.file_path)
    if not file_path.exists():
        logger.warning("image_file_missing", image_id=str(image_id), path=str(file_path))
        raise HTTPException(404, "Image file is missing on disk")

    return FileResponse(
        path=str(file_path),
        media_type="image/png",
        filename=file_path.name,
    )


@router.delete("/{image_id}")
async def delete_generated_image(
    image_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Delete a generated image (removes both the DB row and the file on disk)."""
    stmt = select(GeneratedImage).where(
        GeneratedImage.id == image_id,
        GeneratedImage.user_id == user.id,
    )
    img = (await db.execute(stmt)).scalar_one_or_none()
    if not img:
        raise HTTPException(404, "Image not found")

    # Try to remove the file (don't crash if it's already gone)
    try:
        Path(img.file_path).unlink(missing_ok=True)
    except Exception as e:
        logger.warning("image_file_delete_failed", path=img.file_path, error=str(e))

    await db.delete(img)
    await db.commit()
    logger.info("image_deleted", image_id=str(image_id), user_id=str(user.id))
    return {"ok": True}
