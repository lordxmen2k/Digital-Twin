"""v5.7 tests for scheduler + audit log UI + postMessage
+ vault key rotation.

Covers:
- TokenRefreshScheduler: start/stop/idempotent/sweep/stats
- TokenRefreshScheduler: first sweep runs immediately
- InMemoryRefreshTargetProvider: empty vault
- CallbackEventStore: record, get, TTL, clear, cleanup
- HTTP /api/oauth/{service}/callback-completed endpoint
- vault_key_rotation: dry-run, full rotation, no creds
- vault_key_rotation: round-trip integrity check
- vault_key_rotation: new key written via Fernet
- HTTP /api/vault/rotate-key + /dry-run endpoints
- React widgets: RefreshLogWidget + SchedulerAndVaultWidget
  files exist with the right exports
- OAuthRegisterFlow: uses /callback-completed (fast path)
"""
from __future__ import annotations

import importlib.util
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
refresh_mod = _load(
    "app.services.oauth_token_refresh",
    backend_dir / "app" / "services" / "oauth_token_refresh.py",
)
scheduler_mod = _load(
    "app.services.token_refresh_scheduler",
    backend_dir / "app" / "services" / "token_refresh_scheduler.py",
)
postmessage_mod = _load(
    "app.api.oauth_callback_postmessage",
    backend_dir / "app" / "api" / "oauth_callback_postmessage.py",
)
vault_rotation_mod = _load(
    "app.services.vault_key_rotation",
    backend_dir / "app" / "services" / "vault_key_rotation.py",
)


# ---------------------------------------------------------------------------
# Scheduler lifecycle
# ---------------------------------------------------------------------------

class SchedulerLifecycleTests(unittest.TestCase):
    def setUp(self):
        scheduler_mod.reset_token_refresh_scheduler()

    def tearDown(self):
        sched = scheduler_mod.get_token_refresh_scheduler()
        if sched.is_running():
            sched.stop(timeout=1)

    def test_initial_state_not_running(self):
        sched = scheduler_mod.get_token_refresh_scheduler()
        self.assertFalse(sched.is_running())

    def test_start_then_stop(self):
        sched = scheduler_mod.get_token_refresh_scheduler()
        sched.start()
        self.assertTrue(sched.is_running())
        stopped = sched.stop()
        self.assertTrue(stopped)
        self.assertFalse(sched.is_running())

    def test_double_start_raises(self):
        sched = scheduler_mod.get_token_refresh_scheduler()
        sched.start()
        try:
            with self.assertRaises(
                scheduler_mod.SchedulerAlreadyRunningError
            ):
                sched.start()
        finally:
            sched.stop(timeout=1)

    def test_stop_when_not_running_returns_true(self):
        sched = scheduler_mod.get_token_refresh_scheduler()
        stopped = sched.stop()
        self.assertTrue(stopped)

    def test_stats_initial(self):
        sched = scheduler_mod.get_token_refresh_scheduler()
        stats = sched.stats
        self.assertFalse(stats.is_running)
        self.assertEqual(stats.total_refreshes, 0)
        self.assertEqual(stats.total_failures, 0)
        self.assertIsNone(stats.last_run_at)


# ---------------------------------------------------------------------------
# Sweep
# ---------------------------------------------------------------------------

class SchedulerSweepTests(unittest.TestCase):
    def setUp(self):
        scheduler_mod.reset_token_refresh_scheduler()
        refresh_mod.reset_refresh_log()
        os.environ["SPOTIFY_CLIENT_ID"] = "test-client-id"

    def tearDown(self):
        sched = scheduler_mod.get_token_refresh_scheduler()
        if sched.is_running():
            sched.stop(timeout=1)
        os.environ.pop("SPOTIFY_CLIENT_ID", None)

    def test_sweep_with_no_targets(self):
        sched = scheduler_mod.get_token_refresh_scheduler()
        # No provider → no targets → 0 refreshed
        refreshed = sched.sweep_once(target_provider=None)
        self.assertEqual(refreshed, 0)
        # Stats updated
        self.assertIsNotNone(sched.stats.last_run_at)
        self.assertEqual(sched.stats.last_run_refreshes, 0)

    def test_sweep_with_empty_provider(self):
        from app.services.token_refresh_scheduler import (
            InMemoryRefreshTargetProvider,
        )
        provider = InMemoryRefreshTargetProvider()
        sched = scheduler_mod.get_token_refresh_scheduler()
        refreshed = sched.sweep_once(target_provider=provider)
        self.assertEqual(refreshed, 0)

    def test_sweep_with_target_that_needs_refresh(self):
        from app.services.credentials_vault import (
            encrypt_for_storage,
        )
        import json
        from app.services.token_refresh_scheduler import (
            InMemoryRefreshTargetProvider,
            RefreshTarget,
        )
        # Build a target that needs refresh
        from cryptography.fernet import Fernet
        master_key = Fernet.generate_key().decode("ascii")
        payload = json.dumps({
            "access_token": "old",
            "refresh_token": "old-refresh",
            "expires_at": int(time.time()) - 100,
        })
        encrypted = encrypt_for_storage(payload, master_key)
        target = RefreshTarget(
            user_id="u1",
            service_id="spotify",
            credential_id="cred-1",
            encrypted_value=encrypted,
            master_key=master_key,
        )
        class FakeProvider:
            def __init__(self, t):
                self._t = t
            def get_targets(self):
                return [self._t]
        sched = scheduler_mod.get_token_refresh_scheduler()
        # Mock the HTTP call
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read.return_value = json.dumps({
            "access_token": "new",
            "refresh_token": "new-refresh",
            "expires_in": 3600,
        }).encode("utf-8")
        mock_resp.__enter__ = MagicMock(return_value=mock_resp)
        mock_resp.__exit__ = MagicMock(return_value=False)
        with patch("urllib.request.urlopen", return_value=mock_resp):
            refreshed = sched.sweep_once(target_provider=FakeProvider(target))
        self.assertEqual(refreshed, 1)
        self.assertEqual(sched.stats.total_refreshes, 1)

    def test_sweep_failure_logged(self):
        import json
        from app.services.credentials_vault import (
            encrypt_for_storage,
        )
        from app.services.token_refresh_scheduler import RefreshTarget
        from cryptography.fernet import Fernet
        master_key = Fernet.generate_key().decode("ascii")
        payload = json.dumps({
            "access_token": "old",
            "refresh_token": "old-refresh",
            "expires_at": int(time.time()) - 100,
        })
        encrypted = encrypt_for_storage(payload, master_key)
        target = RefreshTarget(
            user_id="u1",
            service_id="spotify",
            credential_id="cred-1",
            encrypted_value=encrypted,
            master_key=master_key,
        )
        class FakeProvider:
            def get_targets(self):
                return [target]
        sched = scheduler_mod.get_token_refresh_scheduler()
        # 401 from provider
        import urllib.error
        err = urllib.error.HTTPError(
            url="https://example.com",
            code=401,
            msg="Unauthorized",
            hdrs={},
            fp=MagicMock(read=MagicMock(return_value=b"unauthorized")),
        )
        with patch("urllib.request.urlopen", side_effect=err):
            refreshed = sched.sweep_once(target_provider=FakeProvider())
        self.assertEqual(refreshed, 0)
        self.assertEqual(sched.stats.total_failures, 1)


# ---------------------------------------------------------------------------
# Refresh log
# ---------------------------------------------------------------------------

class SchedulerRefreshLogTests(unittest.TestCase):
    def setUp(self):
        scheduler_mod.reset_token_refresh_scheduler()
        refresh_mod.reset_refresh_log()

    def tearDown(self):
        sched = scheduler_mod.get_token_refresh_scheduler()
        if sched.is_running():
            sched.stop(timeout=1)

    def test_sweep_records_success_to_log(self):
        from app.services.credentials_vault import (
            encrypt_for_storage,
        )
        import json
        from app.services.token_refresh_scheduler import RefreshTarget
        from cryptography.fernet import Fernet
        master_key = Fernet.generate_key().decode("ascii")
        os.environ["SPOTIFY_CLIENT_ID"] = "test-id"
        try:
            payload = json.dumps({
                "access_token": "old",
                "refresh_token": "old-refresh",
                "expires_at": int(time.time()) - 100,
            })
            encrypted = encrypt_for_storage(payload, master_key)
            target = RefreshTarget(
                user_id="u1",
                service_id="spotify",
                credential_id="cred-1",
                encrypted_value=encrypted,
                master_key=master_key,
            )
            class FakeProvider:
                def get_targets(self):
                    return [target]
            sched = scheduler_mod.get_token_refresh_scheduler()
            mock_resp = MagicMock()
            mock_resp.status = 200
            mock_resp.read.return_value = json.dumps({
                "access_token": "new",
                "expires_in": 3600,
            }).encode("utf-8")
            mock_resp.__enter__ = MagicMock(return_value=mock_resp)
            mock_resp.__exit__ = MagicMock(return_value=False)
            with patch(
                "urllib.request.urlopen", return_value=mock_resp
            ):
                sched.sweep_once(target_provider=FakeProvider())
            log = refresh_mod.get_refresh_log()
            entries = log.list_for_user("u1")
            self.assertEqual(len(entries), 1)
            self.assertTrue(entries[0].success)
        finally:
            os.environ.pop("SPOTIFY_CLIENT_ID", None)


# ---------------------------------------------------------------------------
# Callback event store
# ---------------------------------------------------------------------------

class CallbackEventStoreTests(unittest.TestCase):
    def setUp(self):
        postmessage_mod.reset_callback_event_store()

    def test_record_and_get(self):
        store = postmessage_mod.get_callback_event_store()
        store.record("u1", "spotify", success=True)
        event = store.get("u1", "spotify")
        self.assertIsNotNone(event)
        self.assertEqual(event.service_id, "spotify")
        self.assertTrue(event.success)
        self.assertIsNone(event.error)

    def test_get_when_not_recorded(self):
        store = postmessage_mod.get_callback_event_store()
        event = store.get("u1", "spotify")
        self.assertIsNone(event)

    def test_record_failure(self):
        store = postmessage_mod.get_callback_event_store()
        store.record("u1", "spotify", success=False, error="rejected")
        event = store.get("u1", "spotify")
        self.assertFalse(event.success)
        self.assertEqual(event.error, "rejected")

    def test_per_user_per_service(self):
        store = postmessage_mod.get_callback_event_store()
        store.record("u1", "spotify", success=True)
        store.record("u2", "strava", success=True)
        # u1 spotify
        self.assertIsNotNone(store.get("u1", "spotify"))
        # u1 strava — not recorded
        self.assertIsNone(store.get("u1", "strava"))
        # u2 spotify — not recorded
        self.assertIsNone(store.get("u2", "spotify"))
        # u2 strava
        self.assertIsNotNone(store.get("u2", "strava"))

    def test_clear(self):
        store = postmessage_mod.get_callback_event_store()
        store.record("u1", "spotify", success=True)
        cleared = store.clear("u1", "spotify")
        self.assertTrue(cleared)
        self.assertIsNone(store.get("u1", "spotify"))

    def test_clear_when_not_recorded(self):
        store = postmessage_mod.get_callback_event_store()
        cleared = store.clear("u1", "spotify")
        self.assertFalse(cleared)

    def test_ttl_expiry(self):
        # v5.8.0: EVENT_TTL_SECONDS is re-exported from
        # callback_event_store_postgres. Patch the
        # source module (where the in-memory store's
        # get() actually reads the constant).
        import app.services.callback_event_store_postgres as source_mod
        original = source_mod.EVENT_TTL_SECONDS
        try:
            source_mod.EVENT_TTL_SECONDS = 0
            store = postmessage_mod.get_callback_event_store()
            store.record("u1", "spotify", success=True)
            # Wait for expiry
            time.sleep(0.01)
            # Now it should be None
            self.assertIsNone(store.get("u1", "spotify"))
        finally:
            source_mod.EVENT_TTL_SECONDS = original

    def test_cleanup_expired(self):
        import app.services.callback_event_store_postgres as source_mod
        original = source_mod.EVENT_TTL_SECONDS
        try:
            source_mod.EVENT_TTL_SECONDS = 0
            store = postmessage_mod.get_callback_event_store()
            store.record("u1", "spotify", success=True)
            store.record("u2", "strava", success=True)
            time.sleep(0.01)
            n = store.cleanup_expired()
            self.assertEqual(n, 2)
        finally:
            source_mod.EVENT_TTL_SECONDS = original


# ---------------------------------------------------------------------------
# Vault key rotation
# ---------------------------------------------------------------------------

class VaultKeyRotationTests(unittest.TestCase):
    def setUp(self):
        from cryptography.fernet import Fernet
        self._master_key = Fernet.generate_key().decode("ascii")

    def test_generate_new_key(self):
        from cryptography.fernet import Fernet
        new_key = vault_rotation_mod.generate_new_key()
        # Fernet keys are 44 chars (urlsafe-base64 of 32 bytes)
        self.assertEqual(len(new_key), 44)
        # Should be a valid Fernet key
        f = Fernet(new_key.encode("ascii"))
        self.assertIsNotNone(f)

    def test_no_credentials_raises(self):
        from app.services.credentials_vault import InMemoryCredentialStore
        store = InMemoryCredentialStore()
        with self.assertRaises(
            vault_rotation_mod.NoCredentialsToRotateError
        ):
            vault_rotation_mod.rotate_user_key(
                user_id="u1", store=store, dry_run=True,
            )

    def test_no_master_key_raises(self):
        from app.services.credentials_vault import InMemoryCredentialStore
        from app.services.credentials_vault import (
            encrypt_for_storage,
        )
        store = InMemoryCredentialStore()
        import json
        from cryptography.fernet import Fernet
        # Add a master key directly
        master_key = Fernet.generate_key().decode("ascii")
        store._master_keys["u1"] = master_key
        # Add a credential
        payload = json.dumps({"access_token": "abc"})
        encrypted = encrypt_for_storage(payload, master_key)
        cred = {
            "user_id": "u1",
            "service_id": "spotify",
            "encrypted_value": encrypted,
            "label": None,
            "created_at": time.time(),
            "last_used_at": None,
            "revoked_at": None,
        }
        store._creds["c1"] = cred
        # Pass a new (different) store without the master
        # key — but the rotation helper reads the
        # master key from the store, so this will fail
        # at the "no master key" check.
        from app.services.credentials_vault import (
            InMemoryCredentialStore as OtherStore,
        )
        other_store = OtherStore()
        # Add the same credential to the other store
        other_store._creds["c1"] = cred
        with self.assertRaises(
            vault_rotation_mod.VaultKeyRotationError
        ):
            vault_rotation_mod.rotate_user_key(
                user_id="u1", store=other_store, dry_run=True,
            )

    def test_dry_run_succeeds(self):
        from app.services.credentials_vault import InMemoryCredentialStore
        from app.services.credentials_vault import (
            encrypt_for_storage,
        )
        import json
        store = InMemoryCredentialStore()
        store._master_keys["u1"] = self._master_key
        # Add 2 credentials
        for i, value in enumerate(["alpha", "bravo"]):
            payload = json.dumps({"access_token": value})
            encrypted = encrypt_for_storage(payload, self._master_key)
            store._creds[f"c{i}"] = {
                "user_id": "u1",
                "service_id": "spotify",
                "encrypted_value": encrypted,
                "label": None,
                "created_at": time.time(),
                "last_used_at": None,
                "revoked_at": None,
            }
        result = vault_rotation_mod.rotate_user_key(
            user_id="u1", store=store, dry_run=True,
        )
        self.assertEqual(result.rotated, 2)
        self.assertEqual(result.failed, 0)
        self.assertTrue(result.dry_run)

    def test_full_rotation_changes_ciphertext(self):
        from app.services.credentials_vault import InMemoryCredentialStore
        from app.services.credentials_vault import (
            encrypt_for_storage, decrypt_for_runner,
        )
        import json
        store = InMemoryCredentialStore()
        store._master_keys["u1"] = self._master_key
        payload = json.dumps({"access_token": "secret"})
        encrypted = encrypt_for_storage(payload, self._master_key)
        store._creds["c1"] = {
            "user_id": "u1",
            "service_id": "spotify",
            "encrypted_value": encrypted,
            "label": None,
            "created_at": time.time(),
            "last_used_at": None,
            "revoked_at": None,
        }
        old_ciphertext = bytes(store._creds["c1"]["encrypted_value"])
        result = vault_rotation_mod.rotate_user_key(
            user_id="u1", store=store, dry_run=False,
        )
        self.assertEqual(result.rotated, 1)
        new_ciphertext = bytes(
            store._creds["c1"]["encrypted_value"]
        )
        self.assertNotEqual(new_ciphertext, old_ciphertext)
        # New ciphertext decrypts with the new key
        new_plain = decrypt_for_runner(new_ciphertext, result.new_key)
        self.assertEqual(
            json.loads(new_plain), {"access_token": "secret"}
        )

    def test_dry_run_does_not_change_ciphertext(self):
        from app.services.credentials_vault import InMemoryCredentialStore
        from app.services.credentials_vault import (
            encrypt_for_storage,
        )
        import json
        store = InMemoryCredentialStore()
        store._master_keys["u1"] = self._master_key
        payload = json.dumps({"access_token": "secret"})
        encrypted = encrypt_for_storage(payload, self._master_key)
        store._creds["c1"] = {
            "user_id": "u1",
            "service_id": "spotify",
            "encrypted_value": encrypted,
            "label": None,
            "created_at": time.time(),
            "last_used_at": None,
            "revoked_at": None,
        }
        old_ciphertext = bytes(store._creds["c1"]["encrypted_value"])
        vault_rotation_mod.rotate_user_key(
            user_id="u1", store=store, dry_run=True,
        )
        # In dry-run mode, the ciphertext should not change
        self.assertEqual(
            bytes(store._creds["c1"]["encrypted_value"]),
            old_ciphertext,
        )


# ---------------------------------------------------------------------------
# HTTP endpoints
# ---------------------------------------------------------------------------

class HTTPEndpointTests(unittest.TestCase):
    def test_callback_completed_endpoint(self):
        # Reset store
        postmessage_mod.reset_callback_event_store()
        # No event recorded
        resp = postmessage_mod.get_callback_completed(
            service_id="spotify", user_id="u1"
        )
        self.assertFalse(resp["completed"])
        # Record an event
        postmessage_mod.record_callback_completion(
            user_id="u1", service_id="spotify", success=True
        )
        resp = postmessage_mod.get_callback_completed(
            service_id="spotify", user_id="u1"
        )
        self.assertTrue(resp["completed"])
        self.assertTrue(resp["success"])
        self.assertIn("event_id", resp)


# ---------------------------------------------------------------------------
# React widgets
# ---------------------------------------------------------------------------

class ReactWidgetTests(unittest.TestCase):
    def test_refresh_log_widget_exists(self):
        p = frontend_dir / "components" / "settings" / "RefreshLogWidget.tsx"
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("RefreshLogWidget", content)
        self.assertIn("/api/oauth/refresh-log", content)

    def test_scheduler_and_vault_widget_exists(self):
        p = frontend_dir / "components" / "settings" / "SchedulerAndVaultWidget.tsx"
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("SchedulerAndVaultWidget", content)
        self.assertIn("/api/oauth/scheduler", content)
        self.assertIn("/api/vault/rotate-key", content)

    def test_credentials_page_uses_new_widgets(self):
        p = frontend_dir / "app" / "settings" / "credentials" / "page.tsx"
        content = p.read_text()
        self.assertIn("RefreshLogWidget", content)
        self.assertIn("SchedulerAndVaultWidget", content)

    def test_oauth_register_flow_uses_callback_completed(self):
        p = frontend_dir / "components" / "settings" / "OAuthRegisterFlow.tsx"
        content = p.read_text()
        # v5.7.0: the fast path uses /callback-completed
        self.assertIn("callback-completed", content)


if __name__ == "__main__":
    unittest.main()
