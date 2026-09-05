"""Memories API: list and delete (forget) memories — requires auth."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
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


# ----- Endpoints -----

@router.get("", response_model=MemoryListResponse)
async def list_memories(
    category: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import func

    # Count
    count_stmt = select(func.count(Memory.id)).where(
        Memory.user_id == user.id,
        Memory.is_deleted == False,  # noqa: E712
    )
    if category:
        count_stmt = count_stmt.where(Memory.category == category)
    total = (await db.execute(count_stmt)).scalar() or 0

    # Page
    stmt = select(Memory).where(
        Memory.user_id == user.id,
        Memory.is_deleted == False,  # noqa: E712
    )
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
    await db.commit()
    logger.info("memory_forgotten", user_id=str(user.id), memory_id=str(memory_id))
    return {"ok": True}
