"""User-stated facts HTTP API (v5.0).

GET    /api/facts                    — list user's facts (all or
                                       filtered by namespace)
POST   /api/facts                    — add a new fact
DELETE /api/facts/{fact_id}         — delete a fact

The /settings/facts page uses these endpoints. Reservoir
scenarios (bill_due_reminder, warranty_return_window, etc.)
read facts via the InMemoryFactStore + user_stated_facts
module, not through this API.

The butler talks about "things you've told me" in the UI,
not "facts" or "user state" or "memory entries".
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.db.models import User
from app.db.session import get_db
from app.services.user_stated_facts import (
    InMemoryFactStore,
    FactStore,
    validate_fact,
)


logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/facts", tags=["facts"])


# ---------------------------------------------------------------------------
# Per-request fact store access (mirrors the credentials pattern)
# ---------------------------------------------------------------------------

_INMEMORY_FACT_STORES: dict[str, InMemoryFactStore] = {}


def _get_fact_store_for_user(user_id: str) -> InMemoryFactStore:
    """Return the in-memory fact store for a given user. Created
    on first access. In v5.0 the butler runs locally on the
    user's machine; a Postgres-backed store is in v5.1."""
    if user_id not in _INMEMORY_FACT_STORES:
        _INMEMORY_FACT_STORES[user_id] = InMemoryFactStore()
    return _INMEMORY_FACT_STORES[user_id]


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class FactOut(BaseModel):
    id: str
    fact_key: str
    fact_value: Any
    fact_source: str
    source_turn_id: str | None
    created_at: datetime
    last_confirmed_at: datetime
    expires_at: datetime | None


class FactCreateIn(BaseModel):
    fact_key: str = Field(..., min_length=1, max_length=100)
    fact_value: Any
    fact_source: str = Field(default="user_stated", max_length=40)
    expires_at: datetime | None = None


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("", response_model=list[FactOut])
async def list_facts(
    namespace: str | None = None,
    current_user: User = Depends(get_current_user_from_access_token),
) -> list[FactOut]:
    """List the user's facts. Optional ?namespace=bills filter
    returns only facts whose key starts with that namespace."""
    store = _get_fact_store_for_user(str(current_user.id))
    facts = store.list_all(str(current_user.id), namespace=namespace)
    return [
        FactOut(
            id=str(f.fact_id),
            fact_key=f.fact_key,
            fact_value=f.fact_value,
            fact_source=f.fact_source,
            source_turn_id=str(f.source_turn_id) if f.source_turn_id else None,
            created_at=f.created_at,
            last_confirmed_at=f.last_confirmed_at,
            expires_at=f.expires_at,
        )
        for f in facts
    ]


@router.post("", response_model=FactOut, status_code=201)
async def create_fact(
    body: FactCreateIn,
    current_user: User = Depends(get_current_user_from_access_token),
) -> FactOut:
    """Store a new fact. The fact is validated (key format,
    value JSON-coercible, source in closed set) before
    insertion. If a fact already exists for this
    (user, fact_key), it's updated (last_confirmed_at bumped)."""
    err = validate_fact(body.fact_key, body.fact_value, body.fact_source)
    if err is not None:
        raise HTTPException(status_code=400, detail=err)
    store = _get_fact_store_for_user(str(current_user.id))
    fid = store.save(
        user_id=str(current_user.id),
        fact_key=body.fact_key,
        fact_value=body.fact_value,
        fact_source=body.fact_source,
        expires_at=body.expires_at,
    )
    facts = store.list_all(str(current_user.id))
    new_fact = next((f for f in facts if str(f.fact_id) == fid), None)
    if new_fact is None:
        raise HTTPException(status_code=500, detail="save returned no fact")
    return FactOut(
        id=str(new_fact.fact_id),
        fact_key=new_fact.fact_key,
        fact_value=new_fact.fact_value,
        fact_source=new_fact.fact_source,
        source_turn_id=str(new_fact.source_turn_id) if new_fact.source_turn_id else None,
        created_at=new_fact.created_at,
        last_confirmed_at=new_fact.last_confirmed_at,
        expires_at=new_fact.expires_at,
    )


@router.delete("/{fact_id}", status_code=204)
async def delete_fact(
    fact_id: str,
    current_user: User = Depends(get_current_user_from_access_token),
) -> None:
    """Delete a fact. The butler never deletes facts on the
    user's behalf — only the user can delete."""
    store = _get_fact_store_for_user(str(current_user.id))
    ok = store.delete(fact_id, str(current_user.id))
    if not ok:
        raise HTTPException(
            status_code=404,
            detail="fact not found",
        )
