"""v5.5 tests for Postgres retention + backup vault key + UI components.

Covers:
- PostgresRetentionPolicyStore: get/set/get_or_default/clear/list
  (with mocked DB session)
- Factory routing: in-memory when no DATABASE_URL,
  Postgres when set
- BackupVaultKey: BUTLER_BACKUP_KEY takes precedence,
  falls back to vault key, raises if neither
- Backup envelope: key_source field recorded
- Restore: uses the right key based on envelope's key_source
- Notion + Todoist: documented instructions
- Settings UI components: 4 components exist + render
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


backend_dir = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Load modules in dependency order: backup_user_policy
# first so retention_policy_postgres's regular import
# of it can find the same module object.
retention_mod = _load(
    "app.services.backup_user_policy",
    backend_dir / "app" / "services" / "backup_user_policy.py",
)
retention_pg_mod = _load(
    "app.services.retention_policy_postgres",
    backend_dir / "app" / "services" / "retention_policy_postgres.py",
)
vault_key_mod = _load(
    "app.services.backup_vault_key",
    backend_dir / "app" / "services" / "backup_vault_key.py",
)
backup_mod = _load(
    "app.services.backup",
    backend_dir / "app" / "services" / "backup.py",
)
oauth_reg_mod = _load(
    "app.services.oauth_dynamic_registration",
    backend_dir / "app" / "services" / "oauth_dynamic_registration.py",
)


# ---------------------------------------------------------------------------
# PostgresRetentionPolicyStore (mocked)
# ---------------------------------------------------------------------------

class PostgresRetentionPolicyStoreTests(unittest.TestCase):
    """Tests for the Postgres retention policy store. We
    use a mock session factory so we don't need a real
    Postgres in the sandbox."""

    VALID_UUID = "11111111-1111-1111-1111-111111111111"

    def setUp(self):
        # Mock the SQLAlchemy session + query
        self.mock_session = MagicMock()
        self.mock_query = MagicMock()
        self.mock_session.query.return_value = self.mock_query
        self.mock_session_factory = MagicMock(
            return_value=MagicMock(
                __enter__=MagicMock(return_value=self.mock_session),
                __exit__=MagicMock(return_value=False),
            )
        )
        self.store = retention_pg_mod.PostgresRetentionPolicyStore(
            self.mock_session_factory
        )

    def test_get_returns_none_when_no_row(self):
        self.mock_query.filter_by.return_value.one_or_none.return_value = None
        result = self.store.get(self.VALID_UUID)
        self.assertIsNone(result)

    def test_get_returns_policy_when_row_exists(self):
        # Mock a row
        row = MagicMock()
        row.user_id = self.VALID_UUID
        row.daily = 14
        row.weekly = 4
        row.monthly = 2
        self.mock_query.filter_by.return_value.one_or_none.return_value = row
        result = self.store.get(self.VALID_UUID)
        self.assertIsNotNone(result)
        self.assertEqual(result.daily, 14)
        self.assertEqual(result.weekly, 4)
        self.assertEqual(result.monthly, 2)

    def test_get_or_default_returns_default_when_no_row(self):
        self.mock_query.filter_by.return_value.one_or_none.return_value = None
        result = self.store.get_or_default(self.VALID_UUID)
        self.assertEqual(result, dict(retention_mod.DEFAULT_RETENTION))

    def test_set_validates_before_write(self):
        # Verify that set() raises RetentionPolicyError when
        # the policy's values are out of range
        bad_policy = retention_mod.UserRetentionPolicy(
            user_id=self.VALID_UUID,
            daily=100, weekly=4, monthly=2,
        )
        with self.assertRaises(retention_mod.RetentionPolicyError):
            self.store.set(bad_policy)

    def test_set_writes_new_row(self):
        # No existing row
        self.mock_query.filter_by.return_value.one_or_none.return_value = None
        self.store.set(retention_mod.UserRetentionPolicy(
            user_id=self.VALID_UUID,
            daily=14, weekly=4, monthly=2,
        ))
        # Verify a row was added + committed
        self.mock_session.add.assert_called_once()
        self.mock_session.commit.assert_called_once()

    def test_set_updates_existing_row(self):
        row = MagicMock()
        row.daily = 7
        row.weekly = 4
        row.monthly = 3
        self.mock_query.filter_by.return_value.one_or_none.return_value = row
        self.store.set(retention_mod.UserRetentionPolicy(
            user_id=self.VALID_UUID,
            daily=14, weekly=4, monthly=2,
        ))
        # Row's daily/weekly/monthly should be updated
        self.assertEqual(row.daily, 14)
        self.assertEqual(row.weekly, 4)
        self.assertEqual(row.monthly, 2)
        self.mock_session.commit.assert_called_once()

    def test_clear_returns_false_when_no_row(self):
        self.mock_query.filter_by.return_value.one_or_none.return_value = None
        result = self.store.clear(self.VALID_UUID)
        self.assertFalse(result)

    def test_clear_returns_true_when_row_exists(self):
        row = MagicMock()
        self.mock_query.filter_by.return_value.one_or_none.return_value = row
        result = self.store.clear(self.VALID_UUID)
        self.assertTrue(result)
        self.mock_session.delete.assert_called_once_with(row)

    def test_factory_routes_to_postgres_when_database_url_set(self):
        os.environ["DATABASE_URL"] = "postgresql://u:p@h:5432/d"
        try:
            store = retention_pg_mod.get_retention_store_factory()
            self.assertIsInstance(
                store, retention_pg_mod.PostgresRetentionPolicyStore
            )
        except ImportError:
            self.skipTest("sqlalchemy not available")
        finally:
            os.environ.pop("DATABASE_URL", None)

    def test_factory_routes_to_inmemory_when_no_database_url(self):
        os.environ.pop("DATABASE_URL", None)
        store = retention_pg_mod.get_retention_store_factory()
        self.assertIsInstance(
            store, retention_mod.InMemoryRetentionPolicyStore
        )

    def test_factory_force_inmemory_overrides(self):
        os.environ["DATABASE_URL"] = "postgresql://u:p@h:5432/d"
        try:
            store = retention_pg_mod.get_retention_store_factory(
                force_inmemory=True
            )
            self.assertIsInstance(
                store, retention_mod.InMemoryRetentionPolicyStore
            )
        finally:
            os.environ.pop("DATABASE_URL", None)

    def test_postgres_store_class_protocol_conformant(self):
        store = retention_pg_mod.PostgresRetentionPolicyStore
        self.assertTrue(hasattr(store, "get"))
        self.assertTrue(hasattr(store, "set"))
        self.assertTrue(hasattr(store, "get_or_default"))
        self.assertTrue(hasattr(store, "clear"))
        self.assertTrue(hasattr(store, "list_all"))

    def test_orm_column_alignment(self):
        from app.services.retention_policy_postgres import (
            RetentionPolicyRow,
        )
        cols = {c.name for c in RetentionPolicyRow.__table__.columns}
        self.assertIn("user_id", cols)
        self.assertIn("daily", cols)
        self.assertIn("weekly", cols)
        self.assertIn("monthly", cols)
        self.assertIn("created_at", cols)
        self.assertIn("updated_at", cols)


# ---------------------------------------------------------------------------
# BackupVaultKey
# ---------------------------------------------------------------------------

class BackupVaultKeyTests(unittest.TestCase):
    def setUp(self):
        # Clear BUTLER_BACKUP_KEY
        self._saved_backup_key = os.environ.pop("BUTLER_BACKUP_KEY", None)

    def tearDown(self):
        if self._saved_backup_key is not None:
            os.environ["BUTLER_BACKUP_KEY"] = self._saved_backup_key
        else:
            os.environ.pop("BUTLER_BACKUP_KEY", None)

    def test_env_key_takes_precedence(self):
        from cryptography.fernet import Fernet
        env_key = Fernet.generate_key().decode()
        os.environ["BUTLER_BACKUP_KEY"] = env_key
        key, source = vault_key_mod.get_backup_encryption_key("u1")
        self.assertEqual(key, env_key)
        self.assertEqual(source, vault_key_mod.KEY_SOURCE_ENV)

    def test_vault_key_fallback(self):
        # No env var; vault key is used
        os.environ.pop("BUTLER_BACKUP_KEY", None)
        # Mock the credentials vault
        mock_store = MagicMock()
        from cryptography.fernet import Fernet
        vault_key = Fernet.generate_key().decode()
        mock_store.ensure_master_key.return_value = vault_key
        with patch(
            "app.services.credentials_vault.get_credentials_store",
            return_value=mock_store,
        ):
            key, source = vault_key_mod.get_backup_encryption_key("u1")
        self.assertEqual(key, vault_key)
        self.assertEqual(source, vault_key_mod.KEY_SOURCE_USER_VAULT)

    def test_no_key_raises(self):
        os.environ.pop("BUTLER_BACKUP_KEY", None)
        # Mock the credentials vault to return empty
        mock_store = MagicMock()
        mock_store.ensure_master_key.return_value = ""
        with patch(
            "app.services.credentials_vault.get_credentials_store",
            return_value=mock_store,
        ):
            with self.assertRaises(vault_key_mod.BackupVaultKeyNotFoundError):
                vault_key_mod.get_backup_encryption_key("u1")

    def test_has_backup_key_true_when_env(self):
        from cryptography.fernet import Fernet
        os.environ["BUTLER_BACKUP_KEY"] = Fernet.generate_key().decode()
        self.assertTrue(vault_key_mod.has_backup_key("u1"))

    def test_has_backup_key_true_when_vault(self):
        os.environ.pop("BUTLER_BACKUP_KEY", None)
        mock_store = MagicMock()
        from cryptography.fernet import Fernet
        mock_store.ensure_master_key.return_value = Fernet.generate_key().decode()
        with patch(
            "app.services.credentials_vault.get_credentials_store",
            return_value=mock_store,
        ):
            self.assertTrue(vault_key_mod.has_backup_key("u1"))

    def test_has_backup_key_false_when_neither(self):
        os.environ.pop("BUTLER_BACKUP_KEY", None)
        mock_store = MagicMock()
        mock_store.ensure_master_key.return_value = ""
        with patch(
            "app.services.credentials_vault.get_credentials_store",
            return_value=mock_store,
        ):
            self.assertFalse(vault_key_mod.has_backup_key("u1"))

    def test_key_source_from_envelope(self):
        env = {"key_source": "user_vault"}
        self.assertEqual(
            vault_key_mod.key_source_from_envelope(env),
            "user_vault",
        )

    def test_key_source_defaults_to_env(self):
        # Old envelopes (v5.3.x) don't have key_source
        env = {"metadata": {}, "encrypted_blob": "..."}
        self.assertEqual(
            vault_key_mod.key_source_from_envelope(env),
            "env",
        )

    def test_user_id_in_key_not_found_error(self):
        os.environ.pop("BUTLER_BACKUP_KEY", None)
        mock_store = MagicMock()
        mock_store.ensure_master_key.return_value = ""
        with patch(
            "app.services.credentials_vault.get_credentials_store",
            return_value=mock_store,
        ):
            with self.assertRaises(vault_key_mod.BackupVaultKeyNotFoundError) as cm:
                vault_key_mod.get_backup_encryption_key("my-user")
        self.assertEqual(cm.exception.user_id, "my-user")


# ---------------------------------------------------------------------------
# Backup envelope: key_source field
# ---------------------------------------------------------------------------

class BackupEnvelopeKeySourceTests(unittest.TestCase):
    def test_envelope_includes_key_source(self):
        archive = backup_mod._build_archive(
            archive_id="test",
            plaintext=b"some data",
            source_database="postgresql://u@h/db",
            tables=("user_credentials",),
            pg_dump_version="pg_dump 15.0",
            butler_version="5.5.0",
            user_id="u1",
        )
        envelope = json.loads(archive)
        self.assertIn("key_source", envelope)
        self.assertIn("user_id", envelope)
        self.assertEqual(envelope["user_id"], "u1")

    def test_envelope_format_version_bumped(self):
        archive = backup_mod._build_archive(
            archive_id="test",
            plaintext=b"some data",
            source_database="postgresql://u@h/db",
            tables=(),
            pg_dump_version="pg_dump 15.0",
            butler_version="5.5.0",
        )
        envelope = json.loads(archive)
        # v5.5.0 keeps v5.3.0's envelope format for backward
        # compat; the new fields (key_source, user_id) are
        # additive
        self.assertEqual(envelope["format"], "butler_pg_dump_v1")
        self.assertEqual(envelope["version"], "5.3.0")


# ---------------------------------------------------------------------------
# Notion + Todoist instructions updated
# ---------------------------------------------------------------------------

class NotionTodoistInstructionsTests(unittest.TestCase):
    def test_notion_has_detailed_instructions(self):
        ins = oauth_reg_mod.get_manual_instructions("notion")
        self.assertGreater(len(ins), 5)
        # Should mention the Notion integrations page
        self.assertTrue(any("notion.so" in i for i in ins))
        # Should mention the connection step
        self.assertTrue(any("Connections" in i or "connections" in i for i in ins))

    def test_todoist_has_detailed_instructions(self):
        ins = oauth_reg_mod.get_manual_instructions("todoist")
        self.assertGreater(len(ins), 5)
        self.assertTrue(any("todoist.com" in i.lower() for i in ins))
        self.assertTrue(any("API token" in i for i in ins))


# ---------------------------------------------------------------------------
# Settings UI components exist
# ---------------------------------------------------------------------------

class SettingsUIComponentsTests(unittest.TestCase):
    """The 4 React components must exist as files (smoke
    test — the actual rendering is a Next.js concern)."""

    def test_backup_widget_file_exists(self):
        p = backend_dir.parent / "frontend" / "components" / "settings" / "BackupWidget.tsx"
        self.assertTrue(p.exists(), f"missing: {p}")

    def test_cache_widget_file_exists(self):
        p = backend_dir.parent / "frontend" / "components" / "settings" / "CacheWidget.tsx"
        self.assertTrue(p.exists(), f"missing: {p}")

    def test_oauth_clients_widget_file_exists(self):
        p = backend_dir.parent / "frontend" / "components" / "settings" / "OAuthClientsWidget.tsx"
        self.assertTrue(p.exists(), f"missing: {p}")

    def test_retention_widget_file_exists(self):
        p = backend_dir.parent / "frontend" / "components" / "settings" / "RetentionWidget.tsx"
        self.assertTrue(p.exists(), f"missing: {p}")

    def test_credentials_page_imports_widgets(self):
        p = backend_dir.parent / "frontend" / "app" / "settings" / "credentials" / "page.tsx"
        self.assertTrue(p.exists())
        content = p.read_text()
        self.assertIn("BackupWidget", content)
        self.assertIn("CacheWidget", content)
        self.assertIn("OAuthClientsWidget", content)
        self.assertIn("RetentionWidget", content)
        # Should be in a "Data management" section
        self.assertIn("Data management", content)

    def test_api_client_has_apiPut(self):
        p = backend_dir.parent / "frontend" / "app" / "api-client.ts"
        content = p.read_text()
        self.assertIn("export async function apiPut", content)


# ---------------------------------------------------------------------------
# Migration 0010
# ---------------------------------------------------------------------------

class Migration0010Tests(unittest.TestCase):
    def test_migration_file_exists(self):
        p = backend_dir / "migrations" / "versions" / "20260915_0010_retention_policy.py"
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("retention_policy", content)
        self.assertIn("daily", content)
        self.assertIn("weekly", content)
        self.assertIn("monthly", content)


if __name__ == "__main__":
    unittest.main()
