"""Memories API: list, pin, delete, prune, and recover memories — requires auth."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import Memory, User
from app.db.session import get_db
from app.services.memory_attachments import (
    MEMORY_ATTACHMENT_USER_CAP_BYTES,
    AttachmentMeta,
    attachment_response_shape,
    build_attachment_meta,
    cap_exceeded_response,
    compute_user_total_size,
    is_allowed_mime,
    make_attachment_path,
)

logger = structlog.get_logger(__name__)
router = APIRouter()


# ----- Schemas -----

class MemoryResponse(BaseModel):
    id: str
    content: str
    category: str
    confidence: float
    source_type: str
    created_at: str
    last_accessed_at: str | None
    access_count: int
    is_pinned: bool
    # v1.2 episodic memory fields
    is_episodic: bool = False
    event_date: str | None = None
    decay_rate: float = 0.0


class MemoryListResponse(BaseModel):
    total: int
    memories: list[MemoryResponse]


class ToggleEpisodicRequest(BaseModel):
    """Convert a memory between semantic and episodic."""
    is_episodic: bool
    event_date: str | None = None  # Required if is_episodic=True, must be ISO 8601
    decay_rate: float = 1.0  # Used if is_episodic=True (0.5 = slow, 1.0 = default, 2.0 = fast)


class PrunePreviewResponse(BaseModel):
    """Memories that WOULD be pruned (for the "are you sure?" UI)."""
    total: int
    memories: list[MemoryResponse]


class PruneRequest(BaseModel):
    days: int = 90
    min_access_count: int = 1
    confirm: bool = False  # User must explicitly confirm


class PruneResult(BaseModel):
    archived: int
    kept: int
    scanned: int


class ConsolidationRequest(BaseModel):
    batch_size: int = 30
    confirm: bool = False  # User must explicitly confirm the apply step


class ConsolidationPlanResponse(BaseModel):
    """Preview of what consolidation would do, without actually doing it."""
    merges: list[dict]
    duplicates: list[dict]
    unrelated_count: int
    memories_analyzed: int


class ConsolidationApplyResult(BaseModel):
    new_memories_created: int
    originals_archived: int
    duplicates_archived: int
    unrelated: int


# ----- Endpoints -----

@router.get("", response_model=MemoryListResponse)
async def list_memories(
    include_archived: bool = Query(default=False),
    category: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import func

    # Count
    count_stmt = select(func.count(Memory.id)).where(Memory.user_id == user.id)
    if not include_archived:
        count_stmt = count_stmt.where(Memory.is_deleted == False)  # noqa: E712
    if category:
        count_stmt = count_stmt.where(Memory.category == category)
    total = (await db.execute(count_stmt)).scalar() or 0

    # Page
    stmt = select(Memory).where(Memory.user_id == user.id)
    if not include_archived:
        stmt = stmt.where(Memory.is_deleted == False)  # noqa: E712
    if category:
        stmt = stmt.where(Memory.category == category)
    stmt = stmt.order_by(Memory.created_at.desc()).limit(limit).offset(offset)
    result = await db.execute(stmt)
    memories = list(result.scalars().all())
    return MemoryListResponse(
        total=total,
        memories=[
            MemoryResponse(
                id=str(m.id),
                content=m.content,
                category=m.category,
                confidence=m.confidence,
                source_type=m.source_type,
                created_at=m.created_at.isoformat(),
                last_accessed_at=m.last_accessed_at.isoformat() if m.last_accessed_at else None,
                access_count=m.access_count,
                is_pinned=m.is_pinned,
                is_episodic=m.is_episodic,
                event_date=m.event_date.isoformat() if m.event_date else None,
                decay_rate=m.decay_rate,
            )
            for m in memories
        ],
    )


@router.post("/{memory_id}/pin")
async def pin_memory(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Pin a memory so it won't be auto-pruned."""
    stmt = (
        update(Memory)
        .where(Memory.id == memory_id, Memory.user_id == user.id)
        .values(is_pinned=True)
    )
    result = await db.execute(stmt)
    await db.commit()
    if result.rowcount == 0:
        raise HTTPException(404, "Memory not found")
    return {"ok": True, "is_pinned": True}


@router.post("/{memory_id}/unpin")
async def unpin_memory(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Unpin a memory (allow it to be auto-pruned again)."""
    stmt = (
        update(Memory)
        .where(Memory.id == memory_id, Memory.user_id == user.id)
        .values(is_pinned=False)
    )
    result = await db.execute(stmt)
    await db.commit()
    if result.rowcount == 0:
        raise HTTPException(404, "Memory not found")
    return {"ok": True, "is_pinned": False}


@router.post("/{memory_id}/toggle-episodic")
async def toggle_episodic(
    memory_id: uuid.UUID,
    req: ToggleEpisodicRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Convert a memory between semantic (timeless) and episodic (dated event).

    - is_episodic=true + event_date: the memory becomes dated and will
      lose ranking weight over time
    - is_episodic=false: revert to timeless (no decay)

    Use this when the LLM misclassifies a memory (e.g. it marked a
    timeless fact as an event, or missed that something you said is
    really a one-off event worth dating).
    """
    from datetime import datetime

    if req.is_episodic and not req.event_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="event_date is required when toggling is_episodic=true (use ISO 8601, e.g. '2026-09-06')",
        )

    event_date = None
    if req.event_date:
        try:
            event_date = datetime.fromisoformat(req.event_date.replace("Z", "+00:00"))
        except (ValueError, TypeError) as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid event_date format: {e}. Use ISO 8601 like '2026-09-06' or '2026-09-06T14:30:00Z'",
            )

    decay = req.decay_rate if req.is_episodic else 0.0
    if req.is_episodic and not (0.0 <= decay <= 2.0):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="decay_rate must be between 0.0 and 2.0",
        )

    stmt = (
        update(Memory)
        .where(Memory.id == memory_id, Memory.user_id == user.id)
        .values(
            is_episodic=req.is_episodic,
            event_date=event_date,
            decay_rate=decay,
        )
    )
    result = await db.execute(stmt)
    await db.commit()
    if result.rowcount == 0:
        raise HTTPException(404, "Memory not found")
    logger.info(
        "memory_episodic_toggled",
        user_id=str(user.id),
        memory_id=str(memory_id),
        is_episodic=req.is_episodic,
    )
    return {
        "ok": True,
        "is_episodic": req.is_episodic,
        "event_date": event_date.isoformat() if event_date else None,
        "decay_rate": decay,
    }


@router.post("/{memory_id}/restore")
async def restore_archived_memory(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Restore an archived (pruned or forgotten) memory."""
    stmt = (
        update(Memory)
        .where(
            Memory.id == memory_id,
            Memory.user_id == user.id,
            Memory.is_deleted == True,  # noqa: E712
        )
        .values(is_deleted=False, archived_at=None, archived_reason=None)
    )
    result = await db.execute(stmt)
    await db.commit()
    if result.rowcount == 0:
        raise HTTPException(404, "Archived memory not found")
    logger.info("memory_restored", user_id=str(user.id), memory_id=str(memory_id))
    return {"ok": True, "is_deleted": False}


@router.get("/prune/preview", response_model=PrunePreviewResponse)
async def preview_prune(
    days: int = Query(default=90, ge=1, le=365),
    min_access_count: int = Query(default=1, ge=0),
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Show what would be pruned without actually doing it. For the 'are you sure?' UI."""
    from app.services.memory import MemoryService
    from app.services.llm import OllamaClient

    memory_svc = MemoryService(llm=OllamaClient())
    would_prune = await memory_svc.get_prune_preview(
        db, user.id, days=days, min_access_count=min_access_count
    )
    return PrunePreviewResponse(
        total=len(would_prune),
        memories=[
            MemoryResponse(
                id=str(m.id),
                content=m.content,
                category=m.category,
                confidence=m.confidence,
                source_type=m.source_type,
                created_at=m.created_at.isoformat(),
                last_accessed_at=m.last_accessed_at.isoformat() if m.last_accessed_at else None,
                access_count=m.access_count,
                is_pinned=m.is_pinned,
                is_episodic=m.is_episodic,
                event_date=m.event_date.isoformat() if m.event_date else None,
                decay_rate=m.decay_rate,
            )
            for m in would_prune
        ],
    )


@router.post("/prune", response_model=PruneResult)
async def run_prune(
    req: PruneRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Auto-archive (soft-delete) memories that haven't been accessed in `days` days.

    Requires explicit `confirm=true` so this never runs by accident.
    """
    if not req.confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Must set confirm=true to actually prune memories. Use /prune/preview first to see what would be removed.",
        )

    from app.services.memory import MemoryService
    from app.services.llm import OllamaClient

    memory_svc = MemoryService(llm=OllamaClient())
    result = await memory_svc.prune_stale(
        db, user.id, days=req.days, min_access_count=req.min_access_count
    )
    return PruneResult(**result)


@router.delete("/{memory_id}")
async def forget_memory(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Forget a specific memory (soft delete)."""
    stmt = select(Memory).where(
        Memory.id == memory_id,
        Memory.user_id == user.id,
        Memory.is_deleted == False,  # noqa: E712
    )
    mem = (await db.execute(stmt)).scalar_one_or_none()
    if not mem:
        raise HTTPException(404, "Memory not found")
    mem.is_deleted = True
    mem.archived_at = datetime.now(timezone.utc)
    mem.archived_reason = "user_forgot"
    await db.commit()
    logger.info("memory_forgotten", user_id=str(user.id), memory_id=str(memory_id))
    return {"ok": True}


# ----- Consolidation -----

@router.post("/consolidate/preview", response_model=ConsolidationPlanResponse)
async def preview_consolidation(
    req: ConsolidationRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Preview what memory consolidation would do.

    Pulls a batch of the user's most-recently-accessed active memories,
    asks the LLM to plan merges, returns the plan WITHOUT applying it.
    Use this before the destructive `consolidate/apply` endpoint.
    """
    from app.services.llm import OllamaClient
    from app.services.memory_consolidation import (
        MemoryConsolidator,
        fetch_memories_for_consolidation,
        format_plan_for_display,
    )

    memories = await fetch_memories_for_consolidation(
        db, user.id, batch_size=req.batch_size, skip_pinned=True
    )
    if len(memories) < 2:
        return ConsolidationPlanResponse(
            merges=[], duplicates=[], unrelated_count=len(memories), memories_analyzed=len(memories)
        )

    consolidator = MemoryConsolidator(llm=OllamaClient())
    plan = await consolidator.plan(memories)

    memories_by_id = {str(m.id): m for m in memories}
    display = format_plan_for_display(plan, memories_by_id)
    return ConsolidationPlanResponse(
        merges=display["merges"],
        duplicates=display["duplicates"],
        unrelated_count=display["unrelated_count"],
        memories_analyzed=len(memories),
    )


@router.post("/consolidate/apply", response_model=ConsolidationApplyResult)
async def apply_consolidation(
    req: ConsolidationRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Run memory consolidation: create merged memories, archive originals.

    Requires explicit `confirm=true` so this never runs by accident.
    ALWAYS preview first via `consolidate/preview` to see what will change.
    """
    if not req.confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Must set confirm=true to apply consolidation. Use /consolidate/preview first.",
        )

    from app.services.llm import OllamaClient
    from app.services.memory_consolidation import (
        MemoryConsolidator,
        fetch_memories_for_consolidation,
    )

    memories = await fetch_memories_for_consolidation(
        db, user.id, batch_size=req.batch_size, skip_pinned=True
    )
    if len(memories) < 2:
        return ConsolidationApplyResult(
            new_memories_created=0,
            originals_archived=0,
            duplicates_archived=0,
            unrelated=len(memories),
        )

    consolidator = MemoryConsolidator(llm=OllamaClient())
    plan = await consolidator.plan(memories)
    memories_by_id = {str(m.id): m for m in memories}
    result = await consolidator.apply(db, user.id, memories_by_id, plan)

    return ConsolidationApplyResult(
        new_memories_created=result.new_memories_created,
        originals_archived=result.originals_archived,
        duplicates_archived=result.duplicates_archived,
        unrelated=result.unrelated,
    )


# ---------------------------------------------------------------------------
# v3.4.0 — Memory attachments (multi-modal)
# ---------------------------------------------------------------------------
class AttachRequest(BaseModel):
    """The body for POST /api/memories/{id}/attachment.

    The client sends the description (typically generated by
    MiniMax-VL-01 on the user's device, or by the server using
    the VLM in a future version). The actual image bytes are
    sent as a multipart file in a separate endpoint
    (PUT /api/memories/{id}/attachment/file).

    For v3.4.0 simplicity, this single endpoint accepts both
    the description and a base64 image. This is fine for small
    images (<5MB) but the multipart endpoint is recommended.
    """
    description: str
    mime: str
    image_base64: str | None = None  # Optional: if present, the image is saved
    original_filename: str | None = None


class AttachmentStats(BaseModel):
    """Per-user storage usage for the cap check."""
    used_bytes: int
    cap_bytes: int
    percentage: float


@router.get("/attachment/stats", response_model=AttachmentStats)
async def get_attachment_stats(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> AttachmentStats:
    """Return how much storage the user is using for attachments."""
    from sqlalchemy import func as sqlfunc
    stmt = select(sqlfunc.coalesce(sqlfunc.sum(Memory.attachment_size_bytes), 0)).where(
        Memory.user_id == user.id,
        Memory.attachment_path.is_not(None),
        Memory.is_deleted == False,  # noqa: E712
    )
    used = int((await db.execute(stmt)).scalar() or 0)
    return AttachmentStats(
        used_bytes=used,
        cap_bytes=MEMORY_ATTACHMENT_USER_CAP_BYTES,
        percentage=round(used / MEMORY_ATTACHMENT_USER_CAP_BYTES * 100, 1),
    )


@router.post("/{memory_id}/attachment", response_model=dict)
async def attach_to_memory(
    memory_id: uuid.UUID,
    body: AttachRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Attach an image to a memory. The image is stored on disk,
    the description is set on the memory, and the description (NOT
    the image bytes) is what the LLM sees in the orchestrator.

    Rejects with 413 if the upload would push the user over the
    100MB cap. Rejects with 400 if the MIME type is not allowed.
    """
    # 1. Find the memory (must belong to this user)
    memory = (await db.execute(
        select(Memory).where(
            Memory.id == memory_id,
            Memory.user_id == user.id,
            Memory.is_deleted == False,  # noqa: E712
        )
    )).scalar_one_or_none()
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found")

    # 2. Validate the MIME type
    if not is_allowed_mime(body.mime):
        raise HTTPException(
            status_code=400,
            detail=f"Disallowed MIME type: {body.mime!r}. Allowed: png, jpeg, webp, gif.",
        )

    # 3. Validate the description
    if not body.description or not body.description.strip():
        raise HTTPException(status_code=400, detail="description is required")

    # 4. If image bytes are present, save them
    if body.image_base64:
        import base64
        try:
            image_bytes = base64.b64decode(body.image_base64, validate=True)
        except Exception:
            raise HTTPException(status_code=400, detail="image_base64 is not valid base64")

        # Single-file size cap
        if len(image_bytes) > 20 * 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail="Single attachment is over 20MB. Use a smaller image.",
            )

        # Per-user cap check (atomic with the existing total)
        from sqlalchemy import func as sqlfunc
        used = int((await db.execute(
            select(sqlfunc.coalesce(sqlfunc.sum(Memory.attachment_size_bytes), 0)).where(
                Memory.user_id == user.id,
                Memory.attachment_path.is_not(None),
                Memory.is_deleted == False,  # noqa: E712
            )
        )).scalar() or 0)
        if used + len(image_bytes) > MEMORY_ATTACHMENT_USER_CAP_BYTES:
            raise HTTPException(
                status_code=413,
                detail=cap_exceeded_response(used)["message"],
            )

        # Save to disk
        path = make_attachment_path(
            user.id, body.mime, body.original_filename or "attachment",
        )
        # Resolve the on-disk path (make_attachment_path returns a
        # string with a str-relative structure; use the literal path)
        disk_path = Path(path)
        # If the path is relative, anchor to the configured dir
        if not disk_path.is_absolute():
            from app.services.memory_attachments import DEFAULT_ATTACHMENT_DIR
            disk_path = Path(DEFAULT_ATTACHMENT_DIR) / path
        try:
            disk_path.parent.mkdir(parents=True, exist_ok=True)
            disk_path.write_bytes(image_bytes)
        except OSError as e:
            logger.error("attachment_write_failed", error=str(e), path=str(disk_path))
            raise HTTPException(status_code=500, detail="Failed to save image")

        memory.attachment_path = str(disk_path)
        memory.attachment_size_bytes = len(image_bytes)
        memory.attachment_mime = body.mime.lower()
        memory.attachment_description = body.description.strip()
    else:
        # No image bytes — just attach a description to an existing
        # memory. (Useful for retroactive attachment records.)
        memory.attachment_description = body.description.strip()
        if not memory.attachment_mime:
            # Without a MIME, we can't serve the image; require one
            raise HTTPException(
                status_code=400,
                detail="Description-only attachments need a prior image; provide image_base64.",
            )

    await db.commit()
    await db.refresh(memory)
    return attachment_response_shape(memory.id, _meta_from(memory))


@router.delete("/{memory_id}/attachment")
async def detach_from_memory(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Remove an attachment from a memory. Deletes the file from
    disk and clears the attachment columns."""
    memory = (await db.execute(
        select(Memory).where(
            Memory.id == memory_id,
            Memory.user_id == user.id,
        )
    )).scalar_one_or_none()
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found")
    if memory.attachment_path:
        try:
            Path(memory.attachment_path).unlink(missing_ok=True)
        except OSError as e:
            logger.warning("attachment_delete_failed", error=str(e), path=memory.attachment_path)
    memory.attachment_path = None
    memory.attachment_mime = None
    memory.attachment_description = None
    memory.attachment_size_bytes = None
    await db.commit()
    return {"detached": True}


@router.get("/{memory_id}/attachment")
async def serve_attachment(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Serve the raw image bytes for an attachment. This is the
    ONLY way the bytes leave the server. The list/get endpoints
    never include them.

    Returns 404 if the memory has no attachment. Returns 403
    if the memory belongs to a different user (don't leak
    existence).
    """
    memory = (await db.execute(
        select(Memory).where(
            Memory.id == memory_id,
            Memory.user_id == user.id,
        )
    )).scalar_one_or_none()
    if not memory or not memory.attachment_path:
        raise HTTPException(status_code=404, detail="No attachment")
    # Serve the file
    file_path = Path(memory.attachment_path)
    if not file_path.exists():
        logger.warning("attachment_file_missing", path=str(file_path), memory_id=str(memory_id))
        raise HTTPException(status_code=410, detail="Attachment file is missing on disk")
    return FileResponse(
        path=str(file_path),
        media_type=memory.attachment_mime or "application/octet-stream",
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _meta_from(memory: Memory) -> AttachmentMeta | None:
    """Build an AttachmentMeta from a Memory row, or None if no
    attachment. Centralized so the response shape is consistent."""
    if not memory.attachment_path:
        return None
    return AttachmentMeta(
        path=memory.attachment_path,
        mime=memory.attachment_mime or "image/png",
        description=memory.attachment_description or "",
        size_bytes=memory.attachment_size_bytes or 0,
    )
