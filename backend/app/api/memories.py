"""Memories API: list, pin, delete, prune, and recover memories — requires auth."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import Memory, User
from app.db.session import get_db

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


class MemoryListResponse(BaseModel):
    total: int
    memories: list[MemoryResponse]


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
