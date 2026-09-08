"""v5.4 tests for the settings widgets + per-user retention.

Covers:
- Backup widget: configured, has_key, last_backup_age,
  archive_count, size, retention
- Cache widget: backend, is_connected, stats
- OAuth clients widget: per-service method, configured
- Retention widget: current, default, min, max
- Set retention: validate, store
- Clear retention: revert to default
- Per-user retention affects prune
"""
from __future__ import annotations

import importlib.util
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch


backend_dir = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


widget_mod = _load(
    "app.api.settings_widgets",
    backend_dir / "app" / "api" / "settings_widgets.py",
)
retention_mod = _load(
    "app.services.backup_user_policy",
    backend_dir / "app" / "services" / "backup_user_policy.py",
)
backup_mod = _load(
    "app.services.backup",
    backend_dir / "app" / "services" / "backup.py",
)


# ---------------------------------------------------------------------------
# Per-user retention policy
# ---------------------------------------------------------------------------

class RetentionValidationTests(unittest.TestCase):
    def test_default_retention_values(self):
        self.assertEqual(retention_mod.DEFAULT_RETENTION["daily"], 7)
        self.assertEqual(retention_mod.DEFAULT_RETENTION["weekly"], 4)
        self.assertEqual(retention_mod.DEFAULT_RETENTION["monthly"], 3)

    def test_min_retention_values(self):
        self.assertEqual(retention_mod.MIN_RETENTION["daily"], 1)
        self.assertEqual(retention_mod.MIN_RETENTION["weekly"], 1)
        self.assertEqual(retention_mod.MIN_RETENTION["monthly"], 1)

    def test_max_retention_values(self):
        self.assertEqual(retention_mod.MAX_RETENTION["daily"], 30)
        self.assertEqual(retention_mod.MAX_RETENTION["weekly"], 12)
        self.assertEqual(retention_mod.MAX_RETENTION["monthly"], 12)

    def test_validate_good(self):
        out = retention_mod.validate_retention(
            {"daily": 5, "weekly": 2, "monthly": 1}
        )
        self.assertEqual(out["daily"], 5)
        self.assertEqual(out["weekly"], 2)
        self.assertEqual(out["monthly"], 1)

    def test_validate_fills_defaults(self):
        out = retention_mod.validate_retention({"daily": 5})
        self.assertEqual(out["daily"], 5)
        # Weekly + monthly filled with defaults
        self.assertEqual(out["weekly"], 4)
        self.assertEqual(out["monthly"], 3)

    def test_validate_below_min(self):
        with self.assertRaises(retention_mod.RetentionPolicyError):
            retention_mod.validate_retention({"daily": 0})

    def test_validate_above_max(self):
        with self.assertRaises(retention_mod.RetentionPolicyError):
            retention_mod.validate_retention({"daily": 100})

    def test_validate_non_int(self):
        with self.assertRaises(retention_mod.RetentionPolicyError):
            retention_mod.validate_retention({"daily": "5"})


class InMemoryRetentionStoreTests(unittest.TestCase):
    def test_get_or_default_when_empty(self):
        store = retention_mod.InMemoryRetentionPolicyStore()
        self.assertEqual(
            store.get_or_default("u1"),
            dict(retention_mod.DEFAULT_RETENTION),
        )

    def test_set_and_get(self):
        store = retention_mod.InMemoryRetentionPolicyStore()
        store.set(retention_mod.UserRetentionPolicy(
            user_id="u1", daily=14, weekly=4, monthly=2,
        ))
        self.assertEqual(
            store.get_or_default("u1"),
            {"daily": 14, "weekly": 4, "monthly": 2},
        )

    def test_clear(self):
        store = retention_mod.InMemoryRetentionPolicyStore()
        store.set(retention_mod.UserRetentionPolicy(
            user_id="u1", daily=14, weekly=4, monthly=2,
        ))
        self.assertTrue(store.clear("u1"))
        # After clear, get_or_default returns the default
        self.assertEqual(
            store.get_or_default("u1"),
            dict(retention_mod.DEFAULT_RETENTION),
        )

    def test_clear_nonexistent(self):
        store = retention_mod.InMemoryRetentionPolicyStore()
        self.assertFalse(store.clear("u1"))

    def test_list_all(self):
        store = retention_mod.InMemoryRetentionPolicyStore()
        store.set(retention_mod.UserRetentionPolicy(
            user_id="u1", daily=14, weekly=4, monthly=2,
        ))
        store.set(retention_mod.UserRetentionPolicy(
            user_id="u2", daily=21, weekly=6, monthly=3,
        ))
        all_p = store.list_all()
        self.assertEqual(len(all_p), 2)

    def test_singleton(self):
        a = retention_mod.get_retention_store()
        b = retention_mod.get_retention_store()
        self.assertIs(a, b)

    def test_effective_retention_no_user(self):
        self.assertEqual(
            retention_mod.effective_retention(),
            dict(retention_mod.DEFAULT_RETENTION),
        )

    def test_effective_retention_with_override(self):
        store = retention_mod.get_retention_store()
        store.set(retention_mod.UserRetentionPolicy(
            user_id="u1", daily=14, weekly=4, monthly=2,
        ))
        self.assertEqual(
            retention_mod.effective_retention("u1"),
            {"daily": 14, "weekly": 4, "monthly": 2},
        )


# ---------------------------------------------------------------------------
# Per-user retention affects prune
# ---------------------------------------------------------------------------

class RetentionAffectsPruneTests(unittest.TestCase):
    """The per-user retention override must affect which
    archives the prune keeps."""

    def test_per_user_retention_in_prune(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d1:
            now = time.time()
            # 30 archives within the last day, in a fresh dir
            for i in range(30):
                meta = backup_mod.BackupMetadata(
                    archive_id=f"id-{i}",
                    created_at=now - i * 100,
                    source_database="postgresql://u@h/db",
                    tables=(),
                    size_bytes=100,
                    plaintext_size_bytes=500,
                    pg_dump_version="pg_dump 15.0",
                    butler_version="5.4.0",
                    format_version="5.3.0",
                )
                archive_path = Path(d1) / f"backup-id-{i}.json"
                archive_path.write_text("{}")
                backup_mod._update_manifest(Path(d1), meta)
            # Default retention: 7 daily + 4 weekly + 3 monthly = 14; deletes 16
            deleted_default = backup_mod.prune_old_backups(
                Path(d1), retention={"daily": 7, "weekly": 4, "monthly": 3}
            )
            self.assertEqual(len(deleted_default), 16)
        with tempfile.TemporaryDirectory() as d2:
            now = time.time()
            # Same setup, different dir
            for i in range(30):
                meta = backup_mod.BackupMetadata(
                    archive_id=f"id-{i}",
                    created_at=now - i * 100,
                    source_database="postgresql://u@h/db",
                    tables=(),
                    size_bytes=100,
                    plaintext_size_bytes=500,
                    pg_dump_version="pg_dump 15.0",
                    butler_version="5.4.0",
                    format_version="5.3.0",
                )
                archive_path = Path(d2) / f"backup-id-{i}.json"
                archive_path.write_text("{}")
                backup_mod._update_manifest(Path(d2), meta)
            # Higher override: 20 daily + 4 weekly + 3 monthly = 27; deletes 3
            deleted_override = backup_mod.prune_old_backups(
                Path(d2), retention={"daily": 20, "weekly": 4, "monthly": 3}
            )
            self.assertEqual(len(deleted_override), 3)


# ---------------------------------------------------------------------------
# Settings widgets (smoke tests for the API)
# ---------------------------------------------------------------------------

class SettingsWidgetTests(unittest.TestCase):
    def test_backup_widget(self):
        result = widget_mod.backup_widget()
        self.assertIn("configured", result)
        self.assertIn("has_key", result)
        self.assertIn("archive_count", result)
        self.assertIn("retention", result)

    def test_cache_widget(self):
        result = widget_mod.cache_widget()
        self.assertIn("backend", result)
        self.assertIn("is_connected", result)
        self.assertIn("stats", result)

    def test_oauth_clients_widget(self):
        result = widget_mod.oauth_clients_widget()
        self.assertIn("services", result)
        # Should have 5 services
        self.assertEqual(len(result["services"]), 5)
        for svc in result["services"]:
            self.assertIn("service_id", svc)
            self.assertIn("display_name", svc)
            self.assertIn("registration_method", svc)
            self.assertIn("client_id_configured", svc)

    def test_oauth_clients_widget_method_per_service(self):
        result = widget_mod.oauth_clients_widget()
        methods = {s["service_id"]: s["registration_method"] for s in result["services"]}
        self.assertEqual(methods["spotify"], "dynamic")
        self.assertEqual(methods["strava"], "manual")
        self.assertEqual(methods["pocket"], "manual")
        self.assertEqual(methods["notion"], "manual")
        self.assertEqual(methods["todoist"], "manual")

    def test_retention_widget(self):
        result = widget_mod.retention_widget()
        self.assertIn("current", result)
        self.assertIn("default", result)
        self.assertIn("min", result)
        self.assertIn("max", result)

    def test_set_retention(self):
        result = widget_mod.set_retention(
            user_id="u1", daily=14, weekly=4, monthly=2,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["retention"]["daily"], 14)
        self.assertEqual(result["retention"]["weekly"], 4)
        self.assertEqual(result["retention"]["monthly"], 2)

    def test_set_retention_invalid(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as cm:
            widget_mod.set_retention(
                user_id="u1", daily=100, weekly=4, monthly=2,
            )
        self.assertEqual(cm.exception.status_code, 400)

    def test_clear_retention(self):
        # Set first
        widget_mod.set_retention(
            user_id="u1", daily=14, weekly=4, monthly=2,
        )
        # Clear
        result = widget_mod.clear_retention(user_id="u1")
        self.assertTrue(result["cleared"])
        # Should be back to default
        r = widget_mod.retention_widget(user_id="u1")
        self.assertEqual(r["current"]["daily"], 7)

    def test_format_bytes(self):
        self.assertEqual(widget_mod._format_bytes(500), "500 B")
        self.assertEqual(widget_mod._format_bytes(1024), "1.0 KB")
        self.assertEqual(widget_mod._format_bytes(1024 * 1024), "1.0 MB")
        self.assertEqual(
            widget_mod._format_bytes(1024 * 1024 * 1024), "1.0 GB"
        )

    def test_format_age(self):
        self.assertEqual(widget_mod._format_age(30), "30s ago")
        self.assertEqual(widget_mod._format_age(120), "2m ago")
        self.assertEqual(widget_mod._format_age(3600), "1h ago")
        self.assertEqual(widget_mod._format_age(86400), "1d ago")


# ---------------------------------------------------------------------------
# RegisteredClient
# ---------------------------------------------------------------------------

class RegisteredClientTests(unittest.TestCase):
    def test_not_expired_when_no_expires_at(self):
        client = oauth_reg_mod = __import__(
            "app.services.oauth_dynamic_registration",
            fromlist=["RegisteredClient"],
        ).RegisteredClient(
            service_id="spotify",
            client_id="x",
            client_secret="y",
            registered_at=time.time(),
            expires_at=None,
            method="dynamic",
            raw_response={},
        )
        self.assertFalse(client.is_expired())

    def test_expired_when_past(self):
        from app.services.oauth_dynamic_registration import RegisteredClient
        client = RegisteredClient(
            service_id="spotify",
            client_id="x",
            client_secret="y",
            registered_at=time.time() - 1000,
            expires_at=time.time() - 500,
            method="dynamic",
            raw_response={},
        )
        self.assertTrue(client.is_expired())


if __name__ == "__main__":
    unittest.main()
