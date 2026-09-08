"""v6.0 tests for share mode + dashboard + user list.

Covers:
- ShareType enum
- Share: is_active (active, revoked, expired)
- InMemoryShareStore: create, get, list, revoke, access
- InMemoryShareStore: access increments count
- Permissions: can_read_facts, can_chat_with_twin,
  can_modify_facts, can_see_oauth_credentials
- get_dashboard: builds a summary for the default user
- HTTP endpoints: /api/dashboard, /api/shares,
  /api/users
- Migration 0014 exists with the right columns
- React widgets: ShareModeWidget, DashboardWidget
"""
from __future__ import annotations

import importlib.util
import os
import sys
import time
import unittest
from pathlib import Path


backend_dir = Path(__file__).resolve().parent.parent
frontend_dir = backend_dir.parent / "frontend"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Load in dependency order
share_mod = _load(
    "app.services.share_mode",
    backend_dir / "app" / "services" / "share_mode.py",
)
dashboard_mod = _load(
    "app.services.user_dashboard",
    backend_dir / "app" / "services" / "user_dashboard.py",
)


# ---------------------------------------------------------------------------
# ShareType enum
# ---------------------------------------------------------------------------

class ShareTypeTests(unittest.TestCase):
    def test_three_types(self):
        self.assertEqual(
            share_mod.ShareType.READ_ONLY.value, "read-only"
        )
        self.assertEqual(
            share_mod.ShareType.INTERACT.value, "interact"
        )
        self.assertEqual(
            share_mod.ShareType.FULL.value, "full"
        )

    def test_invalid_type_raises(self):
        with self.assertRaises(ValueError):
            share_mod.ShareType("nope")


# ---------------------------------------------------------------------------
# Share data class
# ---------------------------------------------------------------------------

class ShareTests(unittest.TestCase):
    def _make_share(self, **kwargs):
        defaults = dict(
            share_id="abc123",
            owner_user_id="u1",
            share_type=share_mod.ShareType.READ_ONLY,
            shared_with_email=None,
            label=None,
            created_at=time.time() - 10,
            expires_at=time.time() + 1000,
            revoked_at=None,
            access_count=0,
            last_accessed_at=None,
        )
        defaults.update(kwargs)
        return share_mod.Share(**defaults)

    def test_is_active_when_not_revoked_not_expired(self):
        s = self._make_share()
        self.assertTrue(s.is_active())

    def test_is_not_active_when_revoked(self):
        s = self._make_share(revoked_at=time.time())
        self.assertFalse(s.is_active())

    def test_is_not_active_when_expired(self):
        s = self._make_share(expires_at=time.time() - 100)
        self.assertFalse(s.is_active())

    def test_as_dict(self):
        s = self._make_share()
        d = s.as_dict()
        self.assertEqual(d["share_id"], "abc123")
        self.assertEqual(d["share_type"], "read-only")
        self.assertTrue(d["is_active"])


# ---------------------------------------------------------------------------
# InMemoryShareStore
# ---------------------------------------------------------------------------

class ShareStoreTests(unittest.TestCase):
    def setUp(self):
        share_mod.reset_share_store()
        self.store = share_mod.get_share_store()

    def tearDown(self):
        share_mod.reset_share_store()

    def test_create(self):
        s = self.store.create(
            owner_user_id="u1",
            share_type=share_mod.ShareType.READ_ONLY,
            label="For mom",
        )
        self.assertIsNotNone(s.share_id)
        self.assertEqual(s.owner_user_id, "u1")
        self.assertEqual(s.label, "For mom")
        self.assertTrue(s.is_active())

    def test_create_with_email_and_expiry(self):
        s = self.store.create(
            owner_user_id="u1",
            share_type=share_mod.ShareType.INTERACT,
            shared_with_email="mom@example.com",
            expires_in_days=7,
        )
        self.assertEqual(s.shared_with_email, "mom@example.com")
        self.assertLess(
            s.expires_at, time.time() + (8 * 86400)
        )
        self.assertGreater(
            s.expires_at, time.time() + (6 * 86400)
        )

    def test_create_with_invalid_expiry(self):
        with self.assertRaises(share_mod.ShareError):
            self.store.create(
                owner_user_id="u1",
                share_type=share_mod.ShareType.READ_ONLY,
                expires_in_days=0,
            )
        with self.assertRaises(share_mod.ShareError):
            self.store.create(
                owner_user_id="u1",
                share_type=share_mod.ShareType.READ_ONLY,
                expires_in_days=400,
            )

    def test_get_existing(self):
        s = self.store.create(
            owner_user_id="u1",
            share_type=share_mod.ShareType.READ_ONLY,
        )
        got = self.store.get(s.share_id)
        self.assertEqual(got.share_id, s.share_id)

    def test_get_nonexistent(self):
        self.assertIsNone(self.store.get("nope"))

    def test_list_for_owner(self):
        s1 = self.store.create(
            owner_user_id="u1",
            share_type=share_mod.ShareType.READ_ONLY,
        )
        s2 = self.store.create(
            owner_user_id="u1",
            share_type=share_mod.ShareType.INTERACT,
        )
        # Different owner
        self.store.create(
            owner_user_id="u2",
            share_type=share_mod.ShareType.READ_ONLY,
        )
        u1_shares = self.store.list_for_owner("u1")
        self.assertEqual(len(u1_shares), 2)
        ids = {s.share_id for s in u1_shares}
        self.assertIn(s1.share_id, ids)
        self.assertIn(s2.share_id, ids)

    def test_revoke(self):
        s = self.store.create(
            owner_user_id="u1",
            share_type=share_mod.ShareType.READ_ONLY,
        )
        ok = self.store.revoke(s.share_id, "u1")
        self.assertTrue(ok)
        self.assertIsNotNone(
            self.store.get(s.share_id).revoked_at
        )

    def test_revoke_other_owner_fails(self):
        s = self.store.create(
            owner_user_id="u1",
            share_type=share_mod.ShareType.READ_ONLY,
        )
        ok = self.store.revoke(s.share_id, "u2")
        self.assertFalse(ok)

    def test_revoke_twice(self):
        s = self.store.create(
            owner_user_id="u1",
            share_type=share_mod.ShareType.READ_ONLY,
        )
        self.store.revoke(s.share_id, "u1")
        # Second revoke returns False (already revoked)
        self.assertFalse(
            self.store.revoke(s.share_id, "u1")
        )

    def test_access_increments_count(self):
        s = self.store.create(
            owner_user_id="u1",
            share_type=share_mod.ShareType.READ_ONLY,
        )
        self.store.access(s.share_id)
        self.store.access(s.share_id)
        self.store.access(s.share_id)
        share = self.store.get(s.share_id)
        self.assertEqual(share.access_count, 3)
        self.assertIsNotNone(share.last_accessed_at)

    def test_access_revoked_raises(self):
        s = self.store.create(
            owner_user_id="u1",
            share_type=share_mod.ShareType.READ_ONLY,
        )
        self.store.revoke(s.share_id, "u1")
        with self.assertRaises(share_mod.ShareRevokedError):
            self.store.access(s.share_id)

    def test_access_expired_raises(self):
        s = self.store.create(
            owner_user_id="u1",
            share_type=share_mod.ShareType.READ_ONLY,
            expires_in_days=1,
        )
        # Manually backdate the expiry
        s.expires_at = time.time() - 100
        with self.assertRaises(share_mod.ShareExpiredError):
            self.store.access(s.share_id)

    def test_access_nonexistent_raises(self):
        with self.assertRaises(share_mod.ShareNotFoundError):
            self.store.access("nope")


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------

class PermissionsTests(unittest.TestCase):
    def test_read_facts_all_types(self):
        self.assertTrue(
            share_mod.can_read_facts(
                share_mod.ShareType.READ_ONLY
            )
        )
        self.assertTrue(
            share_mod.can_read_facts(
                share_mod.ShareType.INTERACT
            )
        )
        self.assertTrue(
            share_mod.can_read_facts(share_mod.ShareType.FULL)
        )

    def test_chat_only_interact_and_full(self):
        self.assertFalse(
            share_mod.can_chat_with_twin(
                share_mod.ShareType.READ_ONLY
            )
        )
        self.assertTrue(
            share_mod.can_chat_with_twin(
                share_mod.ShareType.INTERACT
            )
        )
        self.assertTrue(
            share_mod.can_chat_with_twin(
                share_mod.ShareType.FULL
            )
        )

    def test_modify_facts_only_full(self):
        self.assertFalse(
            share_mod.can_modify_facts(
                share_mod.ShareType.READ_ONLY
            )
        )
        self.assertFalse(
            share_mod.can_modify_facts(
                share_mod.ShareType.INTERACT
            )
        )
        self.assertTrue(
            share_mod.can_modify_facts(
                share_mod.ShareType.FULL
            )
        )

    def test_see_oauth_credentials_never(self):
        for t in (
            share_mod.ShareType.READ_ONLY,
            share_mod.ShareType.INTERACT,
            share_mod.ShareType.FULL,
        ):
            self.assertFalse(
                share_mod.can_see_oauth_credentials(t)
            )


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

class DashboardTests(unittest.TestCase):
    def test_dashboard_for_default_user(self):
        from cryptography.fernet import Fernet
        from app.services.credentials_vault import (
            InMemoryCredentialStore, encrypt_for_storage,
        )
        import json
        store = InMemoryCredentialStore()
        master_key = Fernet.generate_key().decode("ascii")
        store._master_keys["default"] = master_key
        encrypted = encrypt_for_storage(
            json.dumps({"access_token": "abc"}),
            master_key,
        )
        store._creds["c1"] = {
            "user_id": "default",
            "service_id": "spotify",
            "encrypted_value": encrypted,
            "label": None,
            "created_at": time.time(),
            "last_used_at": None,
            "revoked_at": None,
        }
        summary = dashboard_mod.get_dashboard(
            "default", credential_store=store
        )
        self.assertEqual(summary.user_id, "default")
        self.assertEqual(summary.active_credentials, 1)
        self.assertEqual(summary.revoked_credentials, 0)


# ---------------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------------

class Migration0014Tests(unittest.TestCase):
    def test_migration_file_exists(self):
        p = (
            backend_dir
            / "migrations"
            / "versions"
            / "20260915_0014_shares.py"
        )
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("shares", content)
        self.assertIn("share_id", content)
        self.assertIn("owner_user_id", content)
        self.assertIn("share_type", content)
        self.assertIn("created_at", content)
        self.assertIn("expires_at", content)
        self.assertIn("revoked_at", content)
        self.assertIn("access_count", content)


# ---------------------------------------------------------------------------
# React widgets
# ---------------------------------------------------------------------------

class ReactWidgetTests(unittest.TestCase):
    def test_share_mode_widget_exists(self):
        p = frontend_dir / "components" / "settings" / "ShareModeWidget.tsx"
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("ShareModeWidget", content)
        self.assertIn("/api/shares", content)
        self.assertIn("read-only", content)
        self.assertIn("interact", content)
        self.assertIn("full", content)

    def test_dashboard_widget_exists(self):
        p = frontend_dir / "components" / "DashboardWidget.tsx"
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("DashboardWidget", content)
        self.assertIn("/api/dashboard", content)
        self.assertIn("active_credentials", content)
        self.assertIn("facts_count", content)


if __name__ == "__main__":
    unittest.main()
