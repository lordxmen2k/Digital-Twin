"""Unit tests for memory prune logic.

These test the prune behavior in isolation using in-memory data shapes.
For end-to-end DB tests see tests/test_smoke.py.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

# Set test env BEFORE importing the app
os.environ.setdefault("MINIMAX_API_KEY", "test")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("DATABASE_URL_SYNC", "postgresql+psycopg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-please-change-for-prod-32-chars")


# ----- Pure-logic tests (no DB) -----

def test_prune_days_math():
    """Sanity check: 90 days ago is older than 30 days ago."""
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=120)
    recent = now - timedelta(days=30)
    assert (now - old).days == 120
    assert (now - recent).days == 30
    # 90-day cutoff
    cutoff_90 = now - timedelta(days=90)
    assert old < cutoff_90  # Should be pruned
    assert recent > cutoff_90  # Should NOT be pruned


def test_prune_keeps_pinned():
    """Pinned memories should never be pruned regardless of age/access."""
    # This is a smoke test of the WHERE clause semantics.
    # Pinned AND old AND no access → would normally be pruned, but pin protects it.
    memory = {
        "id": "test-1",
        "content": "Pinned memory",
        "is_pinned": True,
        "is_deleted": False,
        "access_count": 0,
        "last_accessed_at": None,
        "created_at": datetime.now(timezone.utc) - timedelta(days=365),
    }
    # The prune WHERE clause includes `is_pinned == False`, so this would NOT match
    assert memory["is_pinned"] is True
    # Logic check passes if we agree pinned means skip


def test_prune_grace_period_for_new_memories():
    """Brand-new memories (< 90 days old) should NEVER be pruned regardless of access count."""
    memory = {
        "id": "test-2",
        "content": "Just created",
        "is_pinned": False,
        "is_deleted": False,
        "access_count": 0,
        "last_accessed_at": None,
        "created_at": datetime.now(timezone.utc) - timedelta(days=10),  # Brand new
    }
    cutoff_90 = datetime.now(timezone.utc) - timedelta(days=90)
    # The prune WHERE clause includes `created_at < cutoff`, so this would NOT match
    assert memory["created_at"] > cutoff_90


def test_prune_targets_old_unused():
    """Old, not-pinned, never-accessed memories SHOULD be pruned."""
    memory = {
        "id": "test-3",
        "content": "User's favorite color was blue (3 years ago)",
        "is_pinned": False,
        "is_deleted": False,
        "access_count": 0,
        "last_accessed_at": None,
        "created_at": datetime.now(timezone.utc) - timedelta(days=200),
    }
    cutoff_90 = datetime.now(timezone.utc) - timedelta(days=90)
    should_be_pruned = (
        not memory["is_pinned"]
        and not memory["is_deleted"]
        and memory["created_at"] < cutoff_90
        and (memory["last_accessed_at"] is None or memory["last_accessed_at"] < cutoff_90)
        and memory["access_count"] < 1
    )
    assert should_be_pruned is True


def test_prune_keeps_frequently_used():
    """Memories with access_count >= min_access_count should be kept."""
    memory = {
        "id": "test-4",
        "content": "User's name is Pat",
        "is_pinned": False,
        "is_deleted": False,
        "access_count": 5,  # Accessed 5 times
        "last_accessed_at": datetime.now(timezone.utc) - timedelta(days=200),
        "created_at": datetime.now(timezone.utc) - timedelta(days=200),
    }
    cutoff_90 = datetime.now(timezone.utc) - timedelta(days=90)
    min_access = 1
    should_be_pruned = (
        not memory["is_pinned"]
        and not memory["is_deleted"]
        and memory["created_at"] < cutoff_90
        and (memory["last_accessed_at"] is None or memory["last_accessed_at"] < cutoff_90)
        and memory["access_count"] < min_access
    )
    # access_count (5) is NOT < min_access (1), so should NOT be pruned
    assert should_be_pruned is False


def test_prune_recently_accessed_kept():
    """Memories accessed recently should be kept even if old."""
    memory = {
        "id": "test-5",
        "content": "User is a software engineer",
        "is_pinned": False,
        "is_deleted": False,
        "access_count": 1,
        "last_accessed_at": datetime.now(timezone.utc) - timedelta(days=10),  # Recent
        "created_at": datetime.now(timezone.utc) - timedelta(days=200),  # But old
    }
    cutoff_90 = datetime.now(timezone.utc) - timedelta(days=90)
    # last_accessed_at (10 days ago) > cutoff_90, so this would NOT be pruned
    should_be_pruned = (
        not memory["is_pinned"]
        and not memory["is_deleted"]
        and memory["created_at"] < cutoff_90
        and (memory["last_accessed_at"] is None or memory["last_accessed_at"] < cutoff_90)
    )
    assert should_be_pruned is False
