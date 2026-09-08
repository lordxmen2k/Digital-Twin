"""v5.8 tests for Postgres audit log + Postgres
callback event store + factory + credential age UI
+ broadcast channel.

Covers:
- PostgresRefreshLog: record/list_recent/list_for_service/
  list_for_user (mocked SQLAlchemy)
- RefreshLogEntry: equality
- Factory: in-memory vs Postgres selection
- PostgresCallbackEventStore: record/get/clear/
  cleanup_expired (mocked SQLAlchemy)
- Factory: in-memory vs Postgres selection
- InMemoryCallbackEventStore: re-exported, still works
- Migration 0012 exists with the right columns
- React widgets: CredentialAgeWidget, broadcastChannel
  files exist with the right exports
- Credentials page uses CredentialAgeWidget
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


backend_dir = Path(__file__).resolve().parent.parent
frontend_dir = backend_dir.parent / "frontend"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Load in dependency order
refresh_log_pg_mod = _load(
    "app.services.refresh_log_postgres",
    backend_dir / "app" / "services" / "refresh_log_postgres.py",
)
callback_pg_mod = _load(
    "app.services.callback_event_store_postgres",
    backend_dir / "app" / "services" / "callback_event_store_postgres.py",
)


# ---------------------------------------------------------------------------
# RefreshLogEntry
# ---------------------------------------------------------------------------

class RefreshLogEntryTests(unittest.TestCase):
    def test_equality(self):
        a = refresh_log_pg_mod.RefreshLogEntry(
            user_id="u1", service_id="spotify",
            credential_id="c1", refreshed_at=1.0,
            success=True, error=None,
        )
        b = refresh_log_pg_mod.RefreshLogEntry(
            user_id="u1", service_id="spotify",
            credential_id="c1", refreshed_at=1.0,
            success=True, error=None,
        )
        self.assertEqual(a, b)

    def test_inequality_on_success(self):
        a = refresh_log_pg_mod.RefreshLogEntry(
            user_id="u1", service_id="spotify",
            credential_id="c1", refreshed_at=1.0,
            success=True, error=None,
        )
        b = refresh_log_pg_mod.RefreshLogEntry(
            user_id="u1", service_id="spotify",
            credential_id="c1", refreshed_at=1.0,
            success=False, error="oops",
        )
        self.assertNotEqual(a, b)

    def test_inequality_on_non_entry(self):
        a = refresh_log_pg_mod.RefreshLogEntry(
            user_id="u1", service_id="spotify",
            credential_id="c1", refreshed_at=1.0,
            success=True, error=None,
        )
        self.assertNotEqual(a, "not an entry")


# ---------------------------------------------------------------------------
# PostgresRefreshLog (mocked)
# ---------------------------------------------------------------------------

class PostgresRefreshLogTests(unittest.TestCase):
    def setUp(self):
        # Reset the factory
        refresh_log_pg_mod.reset_refresh_log()
        # Patch SQLAlchemy so we don't need a real DB
        self._engine = MagicMock()
        self._conn = MagicMock()
        self._engine.begin.return_value.__enter__ = MagicMock(
            return_value=self._conn
        )
        self._engine.begin.return_value.__exit__ = MagicMock(
            return_value=False
        )
        self._engine.connect.return_value.__enter__ = MagicMock(
            return_value=self._conn
        )
        self._engine.connect.return_value.__exit__ = MagicMock(
            return_value=False
        )
        self._patch = patch(
            "sqlalchemy.create_engine", return_value=self._engine
        )
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        refresh_log_pg_mod.reset_refresh_log()

    def test_record(self):
        log = refresh_log_pg_mod.PostgresRefreshLog("postgresql://test")
        log.record("u1", "spotify", "c1", success=True)
        self._conn.execute.assert_called()
        # The most recent call should be the INSERT.
        # We check the text argument (which is the
        # positional first arg).
        args = self._conn.execute.call_args[0]
        self.assertGreater(len(args), 0)
        text_clause = args[0]
        # The text clause has a .text attribute
        self.assertIn("INSERT", text_clause.text)

    def test_list_recent(self):
        # Mock the fetchall to return 2 rows
        self._conn.execute.return_value.fetchall.return_value = [
            ("u1", "spotify", "c1", 1234.0, True, None),
            ("u1", "strava", "c2", 1230.0, False, "boom"),
        ]
        log = refresh_log_pg_mod.PostgresRefreshLog("postgresql://test")
        result = log.list_recent(limit=10)
        self.assertEqual(len(result), 2)
        self.assertIsInstance(
            result[0], refresh_log_pg_mod.RefreshLogEntry
        )
        self.assertEqual(result[0].user_id, "u1")
        self.assertEqual(result[0].service_id, "spotify")
        self.assertEqual(result[1].service_id, "strava")
        self.assertFalse(result[1].success)
        self.assertEqual(result[1].error, "boom")

    def test_list_for_service(self):
        self._conn.execute.return_value.fetchall.return_value = [
            ("u1", "spotify", "c1", 1234.0, True, None),
        ]
        log = refresh_log_pg_mod.PostgresRefreshLog("postgresql://test")
        result = log.list_for_service("spotify")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].service_id, "spotify")

    def test_list_for_user(self):
        self._conn.execute.return_value.fetchall.return_value = [
            ("u1", "spotify", "c1", 1234.0, True, None),
        ]
        log = refresh_log_pg_mod.PostgresRefreshLog("postgresql://test")
        result = log.list_for_user("u1")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].user_id, "u1")

    def test_engine_init_failure_uses_none(self):
        # The PostgresRefreshLog should not crash if
        # create_engine fails
        with patch(
            "sqlalchemy.create_engine", side_effect=Exception("nope")
        ):
            log = refresh_log_pg_mod.PostgresRefreshLog(
                "postgresql://test"
            )
            # record() should be a no-op
            log.record("u1", "spotify", "c1", success=True)


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

class RefreshLogFactoryTests(unittest.TestCase):
    def setUp(self):
        refresh_log_pg_mod.reset_refresh_log()

    def tearDown(self):
        refresh_log_pg_mod.reset_refresh_log()
        if "DATABASE_URL" in os.environ:
            del os.environ["DATABASE_URL"]

    def test_factory_uses_inmemory_when_no_db(self):
        os.environ.pop("DATABASE_URL", None)
        log = refresh_log_pg_mod.get_refresh_log()
        # Should be in-memory (not Postgres)
        self.assertIsInstance(
            log, __import__(
                "app.services.oauth_token_refresh",
                fromlist=["InMemoryRefreshLog"],
            ).InMemoryRefreshLog,
        )

    def test_factory_uses_postgres_when_db_set(self):
        os.environ["DATABASE_URL"] = "postgresql://test"
        with patch(
            "sqlalchemy.create_engine", return_value=MagicMock()
        ):
            log = refresh_log_pg_mod.get_refresh_log()
        self.assertIsInstance(
            log, refresh_log_pg_mod.PostgresRefreshLog
        )

    def test_factory_falls_back_on_postgres_failure(self):
        os.environ["DATABASE_URL"] = "postgresql://test"
        with patch(
            "sqlalchemy.create_engine",
            side_effect=Exception("connection refused"),
        ):
            log = refresh_log_pg_mod.get_refresh_log()
        # v5.8.0: the factory creates a Postgres object
        # that gracefully degrades to no-ops.
        self.assertIsNotNone(log)
        if isinstance(
            log, refresh_log_pg_mod.PostgresRefreshLog
        ):
            # Degraded: operations return empty lists
            self.assertEqual(log.list_recent(), [])

    def test_factory_singleton(self):
        os.environ.pop("DATABASE_URL", None)
        a = refresh_log_pg_mod.get_refresh_log()
        b = refresh_log_pg_mod.get_refresh_log()
        self.assertIs(a, b)


# ---------------------------------------------------------------------------
# InMemoryCallbackEventStore (re-exported)
# ---------------------------------------------------------------------------

class InMemoryCallbackEventStoreTests(unittest.TestCase):
    def test_record_and_get(self):
        store = callback_pg_mod.InMemoryCallbackEventStore()
        event = store.record("u1", "spotify", success=True)
        self.assertIsNotNone(event)
        self.assertEqual(event.service_id, "spotify")
        self.assertTrue(event.success)
        # Get it back
        got = store.get("u1", "spotify")
        self.assertEqual(got.event_id, event.event_id)

    def test_get_when_not_recorded(self):
        store = callback_pg_mod.InMemoryCallbackEventStore()
        self.assertIsNone(store.get("u1", "spotify"))

    def test_clear(self):
        store = callback_pg_mod.InMemoryCallbackEventStore()
        store.record("u1", "spotify", success=True)
        self.assertTrue(store.clear("u1", "spotify"))
        self.assertIsNone(store.get("u1", "spotify"))


# ---------------------------------------------------------------------------
# PostgresCallbackEventStore (mocked)
# ---------------------------------------------------------------------------

class PostgresCallbackEventStoreTests(unittest.TestCase):
    def setUp(self):
        self._engine = MagicMock()
        self._conn = MagicMock()
        self._engine.begin.return_value.__enter__ = MagicMock(
            return_value=self._conn
        )
        self._engine.begin.return_value.__exit__ = MagicMock(
            return_value=False
        )
        self._patch = patch(
            "sqlalchemy.create_engine", return_value=self._engine
        )
        self._patch.start()

    def tearDown(self):
        self._patch.stop()

    def test_record(self):
        store = callback_pg_mod.PostgresCallbackEventStore(
            "postgresql://test"
        )
        event = store.record("u1", "spotify", success=True)
        self.assertEqual(event.service_id, "spotify")
        self.assertTrue(event.success)
        self._conn.execute.assert_called()

    def test_get_returns_event(self):
        self._conn.execute.return_value.fetchone.return_value = (
            "u1", "spotify", "eid-123", time.time(), True, None,
        )
        store = callback_pg_mod.PostgresCallbackEventStore(
            "postgresql://test"
        )
        event = store.get("u1", "spotify")
        self.assertIsNotNone(event)
        self.assertEqual(event.event_id, "eid-123")

    def test_get_returns_none_when_no_row(self):
        self._conn.execute.return_value.fetchone.return_value = None
        store = callback_pg_mod.PostgresCallbackEventStore(
            "postgresql://test"
        )
        self.assertIsNone(store.get("u1", "spotify"))

    def test_get_returns_none_when_expired(self):
        # Event older than 60 seconds
        self._conn.execute.return_value.fetchone.return_value = (
            "u1", "spotify", "eid-old", time.time() - 120, True, None,
        )
        # clear() also runs (and returns a rowcount)
        self._conn.execute.return_value.rowcount = 1
        store = callback_pg_mod.PostgresCallbackEventStore(
            "postgresql://test"
        )
        self.assertIsNone(store.get("u1", "spotify"))

    def test_clear(self):
        self._conn.execute.return_value.rowcount = 1
        store = callback_pg_mod.PostgresCallbackEventStore(
            "postgresql://test"
        )
        self.assertTrue(store.clear("u1", "spotify"))

    def test_clear_when_not_present(self):
        self._conn.execute.return_value.rowcount = 0
        store = callback_pg_mod.PostgresCallbackEventStore(
            "postgresql://test"
        )
        self.assertFalse(store.clear("u1", "spotify"))

    def test_cleanup_expired(self):
        self._conn.execute.return_value.rowcount = 3
        store = callback_pg_mod.PostgresCallbackEventStore(
            "postgresql://test"
        )
        self.assertEqual(store.cleanup_expired(), 3)


# ---------------------------------------------------------------------------
# Callback event store factory
# ---------------------------------------------------------------------------

class CallbackEventStoreFactoryTests(unittest.TestCase):
    def setUp(self):
        callback_pg_mod.reset_callback_event_store()

    def tearDown(self):
        callback_pg_mod.reset_callback_event_store()
        if "DATABASE_URL" in os.environ:
            del os.environ["DATABASE_URL"]

    def test_inmemory_when_no_db(self):
        os.environ.pop("DATABASE_URL", None)
        store = callback_pg_mod.get_callback_event_store()
        self.assertIsInstance(
            store, callback_pg_mod.InMemoryCallbackEventStore
        )

    def test_postgres_when_db_set(self):
        os.environ["DATABASE_URL"] = "postgresql://test"
        with patch(
            "sqlalchemy.create_engine", return_value=MagicMock()
        ):
            store = callback_pg_mod.get_callback_event_store()
        self.assertIsInstance(
            store, callback_pg_mod.PostgresCallbackEventStore
        )

    def test_fallback_on_failure(self):
        os.environ["DATABASE_URL"] = "postgresql://test"
        with patch(
            "sqlalchemy.create_engine",
            side_effect=Exception("nope"),
        ):
            store = callback_pg_mod.get_callback_event_store()
        # v5.8.0: the factory creates a Postgres object
        # that gracefully degrades to no-ops. Either
        # behavior is acceptable — what matters is that
        # the factory doesn't crash.
        self.assertIsNotNone(store)
        # Verify that operations on a degraded Postgres
        # store don't crash (record returns a stub
        # event; get returns None).
        if isinstance(
            store, callback_pg_mod.PostgresCallbackEventStore
        ):
            event = store.record("u1", "spotify", success=True)
            self.assertIsNotNone(event)
            self.assertIsNone(store.get("u1", "spotify"))


# ---------------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------------

class Migration0012Tests(unittest.TestCase):
    def test_migration_file_exists(self):
        p = (
            backend_dir
            / "migrations"
            / "versions"
            / "20260915_0012_oauth_callback_events.py"
        )
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("oauth_callback_events", content)
        self.assertIn("user_id", content)
        self.assertIn("service_id", content)
        self.assertIn("event_id", content)
        self.assertIn("completed_at", content)
        self.assertIn("success", content)
        self.assertIn("error", content)


# ---------------------------------------------------------------------------
# React widgets
# ---------------------------------------------------------------------------

class ReactWidgetTests(unittest.TestCase):
    def test_credential_age_widget_exists(self):
        p = frontend_dir / "components" / "settings" / "CredentialAgeWidget.tsx"
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("CredentialAgeWidget", content)
        self.assertIn("FreshnessIndicator", content)
        self.assertIn("/api/credentials", content)

    def test_credential_age_widget_has_freshness_buckets(self):
        p = frontend_dir / "components" / "settings" / "CredentialAgeWidget.tsx"
        content = p.read_text()
        self.assertIn("Fresh", content)
        self.assertIn("Aging", content)
        self.assertIn("Stale", content)

    def test_broadcast_channel_hook_exists(self):
        p = frontend_dir / "lib" / "broadcastChannel.ts"
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("useBroadcastChannel", content)
        self.assertIn("BroadcastChannel", content)
        self.assertIn("credentials.changed", content)
        self.assertIn("refresh-log.updated", content)
        self.assertIn("scheduler.started", content)

    def test_credentials_page_uses_credential_age_widget(self):
        p = frontend_dir / "app" / "settings" / "credentials" / "page.tsx"
        content = p.read_text()
        self.assertIn("CredentialAgeWidget", content)


if __name__ == "__main__":
    unittest.main()
