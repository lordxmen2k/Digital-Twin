"""v5.9 tests for namespaced cache + credential
expiry + credential export.

Covers:
- NamespacedCache: namespace validation, key prefixing,
  get/set/delete/clear_namespace
- namespaced_facts / namespaced_integrations factory
- ExpiryPolicy + InMemoryExpiryPolicyStore
- sweep_user_credentials: disabled policy, old credentials
  revoked, soon-to-expire, recently-used protected,
  manually protected
- protect_credential / unprotect_credential
- export_credentials: with credentials, no creds,
  wrong password, no master key
- import_credentials: round-trip, wrong password,
  invalid format
- Migration 0013 exists with the right columns
- React widgets exist with the right exports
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
ns_cache_mod = _load(
    "app.services.namespaced_cache",
    backend_dir / "app" / "services" / "namespaced_cache.py",
)
expiry_mod = _load(
    "app.services.credential_expiry",
    backend_dir / "app" / "services" / "credential_expiry.py",
)
export_mod = _load(
    "app.services.credential_export",
    backend_dir / "app" / "services" / "credential_export.py",
)


# ---------------------------------------------------------------------------
# NamespacedCache
# ---------------------------------------------------------------------------

class NamespaceValidationTests(unittest.TestCase):
    def test_valid_namespace(self):
        ns_cache_mod.validate_namespace("default")
        ns_cache_mod.validate_namespace("facts-u123")
        ns_cache_mod.validate_namespace("integrations-u_456")
        ns_cache_mod.validate_namespace("a" * 64)

    def test_empty_namespace(self):
        with self.assertRaises(
            ns_cache_mod.InvalidNamespaceError
        ):
            ns_cache_mod.validate_namespace("")

    def test_uppercase_rejected(self):
        with self.assertRaises(
            ns_cache_mod.InvalidNamespaceError
        ):
            ns_cache_mod.validate_namespace("Facts")

    def test_special_chars_rejected(self):
        with self.assertRaises(
            ns_cache_mod.InvalidNamespaceError
        ):
            ns_cache_mod.validate_namespace("facts/u1")
        with self.assertRaises(
            ns_cache_mod.InvalidNamespaceError
        ):
            ns_cache_mod.validate_namespace("facts u1")
        with self.assertRaises(
            ns_cache_mod.InvalidNamespaceError
        ):
            ns_cache_mod.validate_namespace("facts:u1")

    def test_too_long_rejected(self):
        with self.assertRaises(
            ns_cache_mod.InvalidNamespaceError
        ):
            ns_cache_mod.validate_namespace("a" * 65)

    def test_starts_with_digit_rejected(self):
        with self.assertRaises(
            ns_cache_mod.InvalidNamespaceError
        ):
            ns_cache_mod.validate_namespace("1facts")


class NamespacedCacheTests(unittest.TestCase):
    def setUp(self):
        self._backend = MagicMock()
        self._ns = ns_cache_mod.NamespacedCache(
            self._backend, namespace="facts-u1"
        )

    def test_key_prefix(self):
        self._backend.get.return_value = None
        self._ns.get("key1")
        self._backend.get.assert_called_with("facts-u1:key1")

    def test_set_with_ttl(self):
        self._backend.set.return_value = True
        self._ns.set("key1", "value1", ttl_seconds=60)
        self._backend.set.assert_called_with(
            "facts-u1:key1", "value1", ttl_seconds=60
        )

    def test_delete(self):
        self._backend.delete.return_value = True
        self._ns.delete("key1")
        self._backend.delete.assert_called_with("facts-u1:key1")

    def test_clear_namespace_with_delete_prefix(self):
        self._backend.delete_prefix.return_value = 5
        n = self._ns.clear_namespace()
        self.assertEqual(n, 5)
        self._backend.delete_prefix.assert_called_with("facts-u1:")

    def test_clear_namespace_fallback_to_keys(self):
        # No delete_prefix method
        backend = MagicMock(spec=["get", "set", "delete", "keys"])
        backend.keys.return_value = [
            "facts-u1:a",
            "facts-u1:b",
            "integrations-u1:c",
        ]
        ns = ns_cache_mod.NamespacedCache(
            backend, namespace="facts-u1"
        )
        n = ns.clear_namespace()
        self.assertEqual(n, 2)
        # The cross-namespace key wasn't deleted
        self.assertEqual(
            backend.delete.call_count, 2
        )

    def test_stats(self):
        self._backend.stats.return_value = {
            "backend": "in-memory",
            "size": 10,
        }
        s = self._ns.stats()
        self.assertEqual(s["namespace"], "facts-u1")
        self.assertEqual(s["size"], 10)


class NamespacedFactoryTests(unittest.TestCase):
    def test_facts_namespace_format(self):
        ns = ns_cache_mod.namespaced_facts(MagicMock(), "u123")
        self.assertEqual(ns.namespace, "facts-u123")

    def test_integrations_namespace_format(self):
        ns = ns_cache_mod.namespaced_integrations(
            MagicMock(), "u123"
        )
        self.assertEqual(ns.namespace, "integrations-u123")

    def test_refresh_log_namespace_format(self):
        ns = ns_cache_mod.namespaced_refresh_log(MagicMock())
        self.assertEqual(ns.namespace, "refresh-log-meta")


# ---------------------------------------------------------------------------
# ExpiryPolicy + store
# ---------------------------------------------------------------------------

class ExpiryPolicyTests(unittest.TestCase):
    def setUp(self):
        expiry_mod.reset_expiry_policy_store()

    def tearDown(self):
        expiry_mod.reset_expiry_policy_store()

    def test_default_policy_disabled(self):
        store = expiry_mod.get_expiry_policy_store()
        policy = store.get("u1")
        self.assertFalse(policy.enabled)
        self.assertEqual(policy.max_age_days, 90)

    def test_set_and_get(self):
        store = expiry_mod.get_expiry_policy_store()
        p = expiry_mod.ExpiryPolicy(
            user_id="u1",
            enabled=True,
            max_age_days=30,
            soon_warning_days=5,
        )
        store.set(p)
        got = store.get("u1")
        self.assertTrue(got.enabled)
        self.assertEqual(got.max_age_days, 30)
        self.assertEqual(got.soon_warning_days, 5)


# ---------------------------------------------------------------------------
# Sweep
# ---------------------------------------------------------------------------

class SweepTests(unittest.TestCase):
    def setUp(self):
        expiry_mod.reset_expiry_policy_store()
        from cryptography.fernet import Fernet
        self._master_key = Fernet.generate_key().decode("ascii")

    def tearDown(self):
        expiry_mod.reset_expiry_policy_store()

    def test_disabled_policy_does_nothing(self):
        from app.services.credentials_vault import InMemoryCredentialStore
        store = InMemoryCredentialStore()
        store._master_keys["u1"] = self._master_key
        result = expiry_mod.sweep_user_credentials("u1", store=store)
        self.assertEqual(result.revoked, 0)
        self.assertEqual(result.total_credentials, 0)

    def test_old_credential_is_revoked(self):
        from app.services.credentials_vault import (
            InMemoryCredentialStore, encrypt_for_storage,
        )
        import json
        store = InMemoryCredentialStore()
        store._master_keys["u1"] = self._master_key
        # Credential 100 days old
        old_time = time.time() - (100 * 86400)
        store._creds["c1"] = {
            "user_id": "u1",
            "service_id": "spotify",
            "encrypted_value": encrypt_for_storage(
                json.dumps({"access_token": "abc"}),
                self._master_key,
            ),
            "label": None,
            "created_at": old_time,
            "last_used_at": None,
            "revoked_at": None,
        }
        # Enable the policy
        pstore = expiry_mod.get_expiry_policy_store()
        pstore.set(expiry_mod.ExpiryPolicy(
            user_id="u1", enabled=True, max_age_days=90,
        ))
        result = expiry_mod.sweep_user_credentials(
            "u1", store=store, policy_store=pstore
        )
        self.assertEqual(result.revoked, 1)
        # The credential should now have a revoked_at
        self.assertIsNotNone(store._creds["c1"]["revoked_at"])

    def test_recently_used_is_protected(self):
        from app.services.credentials_vault import (
            InMemoryCredentialStore, encrypt_for_storage,
        )
        import json
        store = InMemoryCredentialStore()
        store._master_keys["u1"] = self._master_key
        old_time = time.time() - (100 * 86400)
        # But used yesterday
        yesterday = time.time() - 86400
        store._creds["c1"] = {
            "user_id": "u1",
            "service_id": "spotify",
            "encrypted_value": encrypt_for_storage(
                json.dumps({"access_token": "abc"}),
                self._master_key,
            ),
            "label": None,
            "created_at": old_time,
            "last_used_at": yesterday,
            "revoked_at": None,
        }
        pstore = expiry_mod.get_expiry_policy_store()
        pstore.set(expiry_mod.ExpiryPolicy(
            user_id="u1", enabled=True, max_age_days=90,
            protect_recently_used_days=2,
        ))
        result = expiry_mod.sweep_user_credentials(
            "u1", store=store, policy_store=pstore
        )
        self.assertEqual(result.revoked, 0)

    def test_manually_protected_is_skipped(self):
        from app.services.credentials_vault import (
            InMemoryCredentialStore, encrypt_for_storage,
        )
        import json
        store = InMemoryCredentialStore()
        store._master_keys["u1"] = self._master_key
        old_time = time.time() - (100 * 86400)
        store._creds["c1"] = {
            "user_id": "u1",
            "service_id": "spotify",
            "encrypted_value": encrypt_for_storage(
                json.dumps({"access_token": "abc"}),
                self._master_key,
            ),
            "label": None,
            "created_at": old_time,
            "last_used_at": None,
            "revoked_at": None,
            "metadata": {"protect": True},
        }
        pstore = expiry_mod.get_expiry_policy_store()
        pstore.set(expiry_mod.ExpiryPolicy(
            user_id="u1", enabled=True, max_age_days=90,
        ))
        result = expiry_mod.sweep_user_credentials(
            "u1", store=store, policy_store=pstore
        )
        self.assertEqual(result.revoked, 0)
        self.assertEqual(result.protected_skipped, 1)

    def test_soon_warning(self):
        from app.services.credentials_vault import (
            InMemoryCredentialStore, encrypt_for_storage,
        )
        import json
        store = InMemoryCredentialStore()
        store._master_keys["u1"] = self._master_key
        # 85 days old (within soon warning range)
        eightyfive_days = time.time() - (85 * 86400)
        store._creds["c1"] = {
            "user_id": "u1",
            "service_id": "spotify",
            "encrypted_value": encrypt_for_storage(
                json.dumps({"access_token": "abc"}),
                self._master_key,
            ),
            "label": None,
            "created_at": eightyfive_days,
            "last_used_at": None,
            "revoked_at": None,
        }
        pstore = expiry_mod.get_expiry_policy_store()
        pstore.set(expiry_mod.ExpiryPolicy(
            user_id="u1", enabled=True, max_age_days=90,
            soon_warning_days=7,
        ))
        result = expiry_mod.sweep_user_credentials(
            "u1", store=store, policy_store=pstore
        )
        self.assertEqual(result.revoked, 0)
        self.assertEqual(result.soon_warnings, 1)


# ---------------------------------------------------------------------------
# Protect / unprotect
# ---------------------------------------------------------------------------

class ProtectTests(unittest.TestCase):
    def test_protect_credential(self):
        from app.services.credentials_vault import InMemoryCredentialStore
        store = InMemoryCredentialStore()
        store._creds["c1"] = {
            "user_id": "u1", "service_id": "spotify",
            "encrypted_value": b"x", "label": None,
            "created_at": time.time(), "last_used_at": None,
            "revoked_at": None,
        }
        ok = expiry_mod.protect_credential(store, "u1", "c1")
        self.assertTrue(ok)
        self.assertTrue(store._creds["c1"]["metadata"]["protect"])

    def test_protect_other_user_fails(self):
        from app.services.credentials_vault import InMemoryCredentialStore
        store = InMemoryCredentialStore()
        store._creds["c1"] = {
            "user_id": "u1", "service_id": "spotify",
            "encrypted_value": b"x", "label": None,
            "created_at": time.time(), "last_used_at": None,
            "revoked_at": None,
        }
        ok = expiry_mod.protect_credential(store, "u2", "c1")
        self.assertFalse(ok)

    def test_protect_revoked_fails(self):
        from app.services.credentials_vault import InMemoryCredentialStore
        store = InMemoryCredentialStore()
        store._creds["c1"] = {
            "user_id": "u1", "service_id": "spotify",
            "encrypted_value": b"x", "label": None,
            "created_at": time.time(), "last_used_at": None,
            "revoked_at": time.time(),
        }
        ok = expiry_mod.protect_credential(store, "u1", "c1")
        self.assertFalse(ok)

    def test_unprotect_credential(self):
        from app.services.credentials_vault import InMemoryCredentialStore
        store = InMemoryCredentialStore()
        store._creds["c1"] = {
            "user_id": "u1", "service_id": "spotify",
            "encrypted_value": b"x", "label": None,
            "created_at": time.time(), "last_used_at": None,
            "revoked_at": None,
            "metadata": {"protect": True},
        }
        ok = expiry_mod.unprotect_credential(store, "u1", "c1")
        self.assertTrue(ok)
        self.assertFalse(
            store._creds["c1"]["metadata"]["protect"]
        )


# ---------------------------------------------------------------------------
# Export / import
# ---------------------------------------------------------------------------

class ExportTests(unittest.TestCase):
    def setUp(self):
        from cryptography.fernet import Fernet
        self._master_key = Fernet.generate_key().decode("ascii")

    def test_no_credentials_raises(self):
        from app.services.credentials_vault import InMemoryCredentialStore
        store = InMemoryCredentialStore()
        store._master_keys["u1"] = self._master_key
        with self.assertRaises(
            export_mod.NoCredentialsToExportError
        ):
            export_mod.export_credentials(
                "u1", "password", store=store
            )

    def test_export_with_credentials(self):
        from app.services.credentials_vault import (
            InMemoryCredentialStore, encrypt_for_storage,
        )
        import json
        store = InMemoryCredentialStore()
        store._master_keys["u1"] = self._master_key
        envelope = json.dumps({
            "access_token": "abc",
            "refresh_token": "def",
            "expires_at": 1234567890,
        })
        encrypted = encrypt_for_storage(envelope, self._master_key)
        store._creds["c1"] = {
            "user_id": "u1", "service_id": "spotify",
            "encrypted_value": encrypted, "label": "My Spotify",
            "created_at": time.time(), "last_used_at": None,
            "revoked_at": None,
        }
        result = export_mod.export_credentials(
            "u1", "my-password", store=store
        )
        # Result is a JSON string
        self.assertIsInstance(result, bytes)
        data = json.loads(result.decode("utf-8"))
        self.assertEqual(data["format"], export_mod.EXPORT_FORMAT)
        self.assertEqual(data["user_id"], "u1")
        self.assertEqual(data["credential_count"], 1)
        self.assertIn("ciphertext", data)
        self.assertIn("encryption", data)

    def test_no_master_key_skips_credentials(self):
        from app.services.credentials_vault import (
            InMemoryCredentialStore, encrypt_for_storage,
        )
        import json
        store = InMemoryCredentialStore()
        # No master key
        envelope = json.dumps({"access_token": "abc"})
        encrypted = encrypt_for_storage(envelope, self._master_key)
        store._creds["c1"] = {
            "user_id": "u1", "service_id": "spotify",
            "encrypted_value": encrypted, "label": None,
            "created_at": time.time(), "last_used_at": None,
            "revoked_at": None,
        }
        with self.assertRaises(
            export_mod.NoCredentialsToExportError
        ):
            export_mod.export_credentials(
                "u1", "my-password", store=store
            )


class ImportTests(unittest.TestCase):
    def setUp(self):
        from cryptography.fernet import Fernet
        self._master_key = Fernet.generate_key().decode("ascii")

    def test_export_then_import_round_trip(self):
        from app.services.credentials_vault import (
            InMemoryCredentialStore, encrypt_for_storage,
        )
        import json
        # Build a source store with 1 credential
        src_store = InMemoryCredentialStore()
        src_store._master_keys["u1"] = self._master_key
        envelope = json.dumps({
            "access_token": "abc",
            "refresh_token": "def",
        })
        encrypted = encrypt_for_storage(envelope, self._master_key)
        src_store._creds["c1"] = {
            "user_id": "u1", "service_id": "spotify",
            "encrypted_value": encrypted, "label": None,
            "created_at": time.time(), "last_used_at": None,
            "revoked_at": None,
        }
        # Export
        export_bytes = export_mod.export_credentials(
            "u1", "my-password", store=src_store
        )
        # Build a destination store
        dst_store = InMemoryCredentialStore()
        dst_store._master_keys["u1"] = self._master_key
        # Import
        n = export_mod.import_credentials(
            export_bytes=export_bytes,
            password="my-password",
            user_id="u1",
            store=dst_store,
        )
        self.assertEqual(n, 1)

    def test_wrong_password(self):
        from app.services.credentials_vault import (
            InMemoryCredentialStore, encrypt_for_storage,
        )
        import json
        src_store = InMemoryCredentialStore()
        src_store._master_keys["u1"] = self._master_key
        envelope = json.dumps({"access_token": "abc"})
        encrypted = encrypt_for_storage(envelope, self._master_key)
        src_store._creds["c1"] = {
            "user_id": "u1", "service_id": "spotify",
            "encrypted_value": encrypted, "label": None,
            "created_at": time.time(), "last_used_at": None,
            "revoked_at": None,
        }
        export_bytes = export_mod.export_credentials(
            "u1", "my-password", store=src_store
        )
        dst_store = InMemoryCredentialStore()
        dst_store._master_keys["u1"] = self._master_key
        with self.assertRaises(export_mod.CredentialExportError):
            export_mod.import_credentials(
                export_bytes=export_bytes,
                password="wrong-password",
                user_id="u1",
                store=dst_store,
            )

    def test_invalid_format(self):
        from app.services.credentials_vault import (
            InMemoryCredentialStore,
        )
        dst_store = InMemoryCredentialStore()
        dst_store._master_keys["u1"] = self._master_key
        bad = json.dumps({"format": "unknown"}).encode("utf-8")
        with self.assertRaises(export_mod.InvalidExportFileError):
            export_mod.import_credentials(
                export_bytes=bad,
                password="any",
                user_id="u1",
                store=dst_store,
            )

    def test_invalid_json(self):
        from app.services.credentials_vault import (
            InMemoryCredentialStore,
        )
        dst_store = InMemoryCredentialStore()
        dst_store._master_keys["u1"] = self._master_key
        with self.assertRaises(export_mod.InvalidExportFileError):
            export_mod.import_credentials(
                export_bytes=b"not json",
                password="any",
                user_id="u1",
                store=dst_store,
            )


# ---------------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------------

class Migration0013Tests(unittest.TestCase):
    def test_migration_file_exists(self):
        p = (
            backend_dir
            / "migrations"
            / "versions"
            / "20260915_0013_credential_expiry.py"
        )
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("credential_expiry_policies", content)
        self.assertIn("user_id", content)
        self.assertIn("max_age_days", content)
        self.assertIn("soon_warning_days", content)
        self.assertIn("user_credentials", content)
        self.assertIn("metadata", content)


# ---------------------------------------------------------------------------
# React widgets
# ---------------------------------------------------------------------------

class ReactWidgetTests(unittest.TestCase):
    def test_expiry_policy_widget_exists(self):
        p = frontend_dir / "components" / "settings" / "ExpiryPolicyWidget.tsx"
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("ExpiryPolicyWidget", content)
        self.assertIn("expiry-policy", content)
        self.assertIn("max_age_days", content)

    def test_credential_export_widget_exists(self):
        p = frontend_dir / "components" / "settings" / "CredentialExportWidget.tsx"
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("CredentialExportWidget", content)
        self.assertIn("/api/credentials/export", content)
        self.assertIn("/api/credentials/import", content)

    def test_credentials_page_uses_new_widgets(self):
        p = frontend_dir / "app" / "settings" / "credentials" / "page.tsx"
        content = p.read_text()
        self.assertIn("ExpiryPolicyWidget", content)
        self.assertIn("CredentialExportWidget", content)


if __name__ == "__main__":
    unittest.main()
