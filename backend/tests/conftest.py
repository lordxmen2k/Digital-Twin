"""Shared pytest fixtures for the Digital Twin test suite.

This file runs before any test. It:
1. Loads .env.test if it exists (so test config is consistent)
2. Provides the `app` and `client` fixtures used by test_smoke.py
3. Auto-cleans the DB between test sessions (not between tests, since
   each test uses a unique email and tests are order-independent)
"""
from __future__ import annotations

import os
from pathlib import Path


# Load .env.test BEFORE importing the app
_TEST_ENV = Path(__file__).resolve().parent.parent / ".env.test"
if _TEST_ENV.exists():
    for line in _TEST_ENV.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        # Strip quotes
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


# Make sure critical env vars exist even if .env.test is missing
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-please-change-for-prod-32-chars")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token-not-real")
os.environ.setdefault("MINIMAX_API_KEY", "test-minimax-key-not-real")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://twin:twin@localhost:5432/twin_test")
os.environ.setdefault("DATABASE_URL_SYNC", "postgresql+psycopg://twin:twin@localhost:5432/twin_test")
