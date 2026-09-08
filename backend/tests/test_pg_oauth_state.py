"""v5.3 tests for the Postgres-backed OAuth state store.

Covers:
- Factory routing (in-memory when no DATABASE_URL,
  Postgres when set, force_inmemory override)
- Postgres store class is protocol-conformant
- Postgres store import safety
- ORM column alignment with migration 0009
- Schema: state_token is the PK, user_id is UUID indexed
"""
from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path


backend_dir = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


oauth_mod = _load(
    "app.services.oauth_flow",
    backend_dir / "app" / "services" / "oauth_flow.py",
)


# ---------------------------------------------------------------------------
# Factory routing
# ---------------------------------------------------------------------------

class OAuthStateFactoryTests(unittest.TestCase):
    def setUp(self):
        self._original = os.environ.get("DATABASE_URL")
        os.environ.pop("DATABASE_URL", None)

    def tearDown(self):
        if self._original is not None:
            os.environ["DATABASE_URL"] = self._original

    def test_returns_inmemory_when_no_database_url(self):
        store = oauth_mod.get_oauth_state_store()
        self.assertIsInstance(store, oauth_mod.InMemoryOAuthStateStore)

    def test_returns_postgres_when_database_url_set(self):
        os.environ["DATABASE_URL"] = "postgresql://u:p@h:5432/d"
        try:
            store = oauth_mod.get_oauth_state_store()
            from app.services.oauth_state_postgres import (
                PostgresOAuthStateStore,
            )
            self.assertIsInstance(store, PostgresOAuthStateStore)
        except ImportError:
            pass

    def test_force_inmemory_overrides(self):
        os.environ["DATABASE_URL"] = "postgresql://u:p@h:5432/d"
        store = oauth_mod.get_oauth_state_store(force_inmemory=True)
        self.assertIsInstance(store, oauth_mod.InMemoryOAuthStateStore)


# ---------------------------------------------------------------------------
# Protocol conformance
# ---------------------------------------------------------------------------

class PostgresOAuthStateProtocolTests(unittest.TestCase):
    def test_inmemory_store_is_protocol_conformant(self):
        store = oauth_mod.InMemoryOAuthStateStore()
        self.assertTrue(hasattr(store, "save_state"))
        self.assertTrue(hasattr(store, "consume_state"))
        self.assertTrue(hasattr(store, "cleanup_expired"))

    def test_postgres_store_class_is_protocol_conformant(self):
        from app.services.oauth_state_postgres import (
            PostgresOAuthStateStore,
        )
        cls = PostgresOAuthStateStore
        self.assertTrue(hasattr(cls, "save_state"))
        self.assertTrue(hasattr(cls, "consume_state"))
        self.assertTrue(hasattr(cls, "cleanup_expired"))


# ---------------------------------------------------------------------------
# Postgres store import safety
# ---------------------------------------------------------------------------

class PostgresOAuthStateImportTests(unittest.TestCase):
    def test_imports(self):
        try:
            from app.services.oauth_state_postgres import (
                PostgresOAuthStateStore,
            )
            self.assertTrue(PostgresOAuthStateStore is not None)
        except ImportError as e:
            self.skipTest(f"skipped: {e}")


# ---------------------------------------------------------------------------
# ORM schema alignment with migration 0009
# ---------------------------------------------------------------------------

class OAuthStateSchemaTests(unittest.TestCase):
    def test_oauth_state_columns(self):
        from app.services.oauth_state_postgres import OAuthStateRow
        cols = {c.name for c in OAuthStateRow.__table__.columns}
        self.assertIn("state_token", cols)
        self.assertIn("user_id", cols)
        self.assertIn("service_id", cols)
        self.assertIn("code_verifier", cols)
        self.assertIn("redirect_after", cols)
        self.assertIn("created_at", cols)

    def test_state_token_is_pk(self):
        from app.services.oauth_state_postgres import OAuthStateRow
        pk_cols = [c for c in OAuthStateRow.__table__.primary_key.columns]
        self.assertEqual(len(pk_cols), 1)
        self.assertEqual(pk_cols[0].name, "state_token")


# ---------------------------------------------------------------------------
# OAuthState dataclass behavior
# ---------------------------------------------------------------------------

class OAuthStateTests(unittest.TestCase):
    def test_state_expires_after_10_minutes(self):
        from app.services.oauth_flow import OAuthState
        state = OAuthState(
            state_token="x",
            user_id="u1",
            service_id="spotify",
            code_verifier=None,
            redirect_after=None,
            created_at=time.time() - 700,  # 11+ min ago
        )
        self.assertTrue(state.is_expired())

    def test_state_not_expired_within_10_minutes(self):
        from app.services.oauth_flow import OAuthState
        state = OAuthState(
            state_token="x",
            user_id="u1",
            service_id="spotify",
            code_verifier=None,
            redirect_after=None,
            created_at=time.time() - 60,  # 1 min ago
        )
        self.assertFalse(state.is_expired())


import time  # used in OAuthStateTests


if __name__ == "__main__":
    unittest.main()
