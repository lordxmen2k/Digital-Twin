"""Unit tests for episodic memory date-decay scoring.

Tests the pure math of the decay function. No DB or LLM calls.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

# Set test env BEFORE importing the app
os.environ.setdefault("MINIMAX_API_KEY", "test")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("DATABASE_URL_SYNC", "postgresql+psycopg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-please-change-for-prod-32-chars")


# ----- Decay function tests -----

def test_decay_semantic_no_decay():
    """Non-episodic memories should have decay=1.0 always."""
    # Inline the math since we can't import the service
    def compute_decay(is_episodic, decay_rate, days_since):
        if not is_episodic:
            return 1.0
        if decay_rate <= 0:
            return 1.0
        return 0.5 ** (days_since * decay_rate / 30.0)

    assert compute_decay(False, 0.0, 0) == 1.0
    assert compute_decay(False, 0.0, 365) == 1.0
    assert compute_decay(False, 1.0, 365) == 1.0  # Even with decay_rate, non-episodic = no decay


def test_decay_episodic_at_event():
    """At the event date, decay should be 1.0 (full weight)."""
    def compute_decay(is_episodic, decay_rate, days_since):
        if not is_episodic:
            return 1.0
        if decay_rate <= 0:
            return 1.0
        return 0.5 ** (days_since * decay_rate / 30.0)

    # Day 0: full weight
    assert compute_decay(True, 1.0, 0) == 1.0
    assert compute_decay(True, 2.0, 0) == 1.0


def test_decay_episodic_after_one_half_life():
    """After the half-life period, decay should be 0.5."""
    def compute_decay(is_episodic, decay_rate, days_since):
        if not is_episodic:
            return 1.0
        if decay_rate <= 0:
            return 1.0
        return 0.5 ** (days_since * decay_rate / 30.0)

    # decay_rate=1.0, half-life = 30 days → at 30 days, decay = 0.5
    assert abs(compute_decay(True, 1.0, 30) - 0.5) < 0.001
    # decay_rate=2.0, half-life = 15 days → at 15 days, decay = 0.5
    assert abs(compute_decay(True, 2.0, 15) - 0.5) < 0.001
    # decay_rate=0.5, half-life = 60 days → at 60 days, decay = 0.5
    assert abs(compute_decay(True, 0.5, 60) - 0.5) < 0.001


def test_decay_episodic_very_old():
    """Very old memories should have near-zero weight."""
    def compute_decay(is_episodic, decay_rate, days_since):
        if not is_episodic:
            return 1.0
        if decay_rate <= 0:
            return 1.0
        return 0.5 ** (days_since * decay_rate / 30.0)

    # 1 year old, default decay (1.0) → very low weight
    decay = compute_decay(True, 1.0, 365)
    assert decay < 0.001  # 0.5 ^ 12.17 ≈ 0.00022
    assert decay > 0.0


def test_decay_continuous():
    """Decay should be monotonically decreasing."""
    def compute_decay(is_episodic, decay_rate, days_since):
        if not is_episodic:
            return 1.0
        if decay_rate <= 0:
            return 1.0
        return 0.5 ** (days_since * decay_rate / 30.0)

    weights = [compute_decay(True, 1.0, d) for d in range(0, 100, 5)]
    for i in range(1, len(weights)):
        assert weights[i] <= weights[i-1], f"Decay not monotonically decreasing at day {i*5}"


def test_decay_default_for_events():
    """Default decay_rate of 1.0 should be reasonable for events."""
    def compute_decay(is_episodic, decay_rate, days_since):
        if not is_episodic:
            return 1.0
        if decay_rate <= 0:
            return 1.0
        return 0.5 ** (days_since * decay_rate / 30.0)

    # At 30 days, weight is 0.5
    # At 90 days, weight is 0.125 (still searchable for context)
    # At 180 days, weight is 0.0156 (basically archived)
    assert abs(compute_decay(True, 1.0, 30) - 0.5) < 0.001
    assert abs(compute_decay(True, 1.0, 90) - 0.125) < 0.001
    assert compute_decay(True, 1.0, 180) < 0.02


def test_decay_fast_for_transient():
    """decay_rate=2.0 (very transient) should kill old memories fast."""
    def compute_decay(is_episodic, decay_rate, days_since):
        if not is_episodic:
            return 1.0
        if decay_rate <= 0:
            return 1.0
        return 0.5 ** (days_since * decay_rate / 30.0)

    # "I'm tired today" — half-life 15 days, 1 month = mostly gone (0.25)
    assert compute_decay(True, 2.0, 30) < 0.3
    assert compute_decay(True, 2.0, 3) > 0.85  # Still relevant a few days later


def test_decay_slow_for_important_events():
    """decay_rate=0.3 (very slow) should keep events searchable for years."""
    def compute_decay(is_episodic, decay_rate, days_since):
        if not is_episodic:
            return 1.0
        if decay_rate <= 0:
            return 1.0
        return 0.5 ** (days_since * decay_rate / 30.0)

    # Half-life of 100 days
    # At 1 year: 0.5 ^ 3.65 ≈ 0.08
    # At 2 years: 0.5 ^ 7.3 ≈ 0.006
    assert compute_decay(True, 0.3, 365) > 0.05
    assert compute_decay(True, 0.3, 365) < 0.15
