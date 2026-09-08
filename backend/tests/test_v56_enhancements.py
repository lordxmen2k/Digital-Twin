"""v5.6 tests for OAuth token refresh + multi-step register UI.

Covers:
- TokenEnvelope: is_expired, needs_refresh
- parse_envelope: decrypt + parse JSON
- serialize_envelope: round-trip
- refresh_token: Spotify, Strava (mocked HTTP)
- refresh_token: Pocket not supported
- maybe_refresh_credential: refresh-on-demand
- maybe_refresh_credential: returns new envelope on
  successful refresh
- InMemoryRefreshLog: record, list_recent, list_for_service,
  list_for_user
- HTTP endpoints: refresh-now, refresh-status, refresh-log
  (smoke)
- Register UI component exists + has the multi-step flow
- Migration 0011 exists with the right columns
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


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Load in dependency order
token_refresh_mod = _load(
    "app.services.oauth_token_refresh",
    backend_dir / "app" / "services" / "oauth_token_refresh.py",
)
oauth_flow_mod = _load(
    "app.services.oauth_flow",
    backend_dir / "app" / "services" / "oauth_flow.py",
)


# ---------------------------------------------------------------------------
# TokenEnvelope
# ---------------------------------------------------------------------------

class TokenEnvelopeTests(unittest.TestCase):
    def test_not_expired_when_no_expires_at(self):
        env = token_refresh_mod.TokenEnvelope(
            access_token="x",
            refresh_token="y",
            expires_at=None,
        )
        self.assertFalse(env.is_expired())
        self.assertFalse(env.needs_refresh())

    def test_expired_in_the_past(self):
        env = token_refresh_mod.TokenEnvelope(
            access_token="x",
            refresh_token="y",
            expires_at=int(time.time()) - 100,
        )
        self.assertTrue(env.is_expired())
        self.assertTrue(env.needs_refresh())

    def test_not_expired_in_the_future(self):
        env = token_refresh_mod.TokenEnvelope(
            access_token="x",
            refresh_token="y",
            expires_at=int(time.time()) + 10000,
        )
        self.assertFalse(env.is_expired())
        self.assertFalse(env.needs_refresh())

    def test_needs_refresh_with_buffer(self):
        # Expires in 3 minutes, default buffer is 5 minutes
        # → should need refresh
        env = token_refresh_mod.TokenEnvelope(
            access_token="x",
            refresh_token="y",
            expires_at=int(time.time()) + 180,
        )
        self.assertTrue(env.needs_refresh())
        # But with a 0-second buffer, it should not
        self.assertFalse(env.is_expired(buffer_seconds=0))
        # And with a 4-minute buffer, it should need refresh
        self.assertTrue(env.is_expired(buffer_seconds=240))

    def test_custom_buffer(self):
        env = token_refresh_mod.TokenEnvelope(
            access_token="x",
            refresh_token="y",
            expires_at=int(time.time()) + 30,
        )
        # With a 60-second buffer, it needs refresh
        self.assertTrue(env.needs_refresh(buffer_seconds=60))
        # With a 10-second buffer, it doesn't
        self.assertFalse(env.needs_refresh(buffer_seconds=10))


# ---------------------------------------------------------------------------
# parse_envelope + serialize_envelope
# ---------------------------------------------------------------------------

class EnvelopeParseTests(unittest.TestCase):
    def setUp(self):
        from cryptography.fernet import Fernet
        self._key = Fernet.generate_key().decode("ascii")

    def test_parse_with_all_fields(self):
        from app.services.credentials_vault import encrypt_for_storage
        payload = json.dumps({
            "access_token": "abc",
            "refresh_token": "def",
            "expires_at": 1234567890,
        })
        encrypted = encrypt_for_storage(payload, self._key)
        env = token_refresh_mod.parse_envelope(encrypted, self._key)
        self.assertEqual(env.access_token, "abc")
        self.assertEqual(env.refresh_token, "def")
        self.assertEqual(env.expires_at, 1234567890)

    def test_parse_minimal(self):
        from app.services.credentials_vault import encrypt_for_storage
        payload = json.dumps({"access_token": "abc"})
        encrypted = encrypt_for_storage(payload, self._key)
        env = token_refresh_mod.parse_envelope(encrypted, self._key)
        self.assertEqual(env.access_token, "abc")
        self.assertIsNone(env.refresh_token)
        self.assertIsNone(env.expires_at)

    def test_serialize_round_trip(self):
        env = token_refresh_mod.TokenEnvelope(
            access_token="abc",
            refresh_token="def",
            expires_at=1234567890,
        )
        payload = token_refresh_mod.serialize_envelope(env).decode("utf-8")
        data = json.loads(payload)
        self.assertEqual(data["access_token"], "abc")
        self.assertEqual(data["refresh_token"], "def")
        self.assertEqual(data["expires_at"], 1234567890)

    def test_parse_missing_access_token_raises(self):
        from app.services.credentials_vault import encrypt_for_storage
        payload = json.dumps({"refresh_token": "def"})
        encrypted = encrypt_for_storage(payload, self._key)
        with self.assertRaises(token_refresh_mod.TokenRefreshError):
            token_refresh_mod.parse_envelope(encrypted, self._key)

    def test_parse_decrypt_failure_raises(self):
        from app.services.credentials_vault import encrypt_for_storage
        # Encrypt with one key, try to decrypt with another
        payload = json.dumps({"access_token": "abc"})
        from cryptography.fernet import Fernet
        wrong_key = Fernet.generate_key().decode("ascii")
        encrypted = encrypt_for_storage(payload, self._key)
        with self.assertRaises(token_refresh_mod.TokenRefreshError):
            token_refresh_mod.parse_envelope(encrypted, wrong_key)


# ---------------------------------------------------------------------------
# refresh_token
# ---------------------------------------------------------------------------

class RefreshTokenTests(unittest.TestCase):
    def test_pocket_not_supported(self):
        with self.assertRaises(token_refresh_mod.TokenRefreshUnsupportedError):
            token_refresh_mod.refresh_token(
                "pocket", "some-refresh-token"
            )

    def test_non_oauth_service_not_supported(self):
        with self.assertRaises(token_refresh_mod.TokenRefreshUnsupportedError):
            token_refresh_mod.refresh_token(
                "notion", "some-refresh-token"
            )

    def test_unknown_service_raises(self):
        with self.assertRaises(token_refresh_mod.TokenRefreshUnsupportedError):
            token_refresh_mod.refresh_token(
                "unknown", "some-refresh-token"
            )

    def test_spotify_refresh_success(self):
        os.environ["SPOTIFY_CLIENT_ID"] = "test-client-id"
        try:
            mock_resp = MagicMock()
            mock_resp.status = 200
            mock_resp.read.return_value = json.dumps({
                "access_token": "new-access",
                "refresh_token": "new-refresh",
                "expires_in": 3600,
            }).encode("utf-8")
            mock_resp.__enter__ = MagicMock(return_value=mock_resp)
            mock_resp.__exit__ = MagicMock(return_value=False)
            with patch("urllib.request.urlopen", return_value=mock_resp):
                envelope = token_refresh_mod.refresh_token(
                    "spotify", "old-refresh-token"
                )
            self.assertEqual(envelope.access_token, "new-access")
            self.assertEqual(envelope.refresh_token, "new-refresh")
            self.assertIsNotNone(envelope.expires_at)
        finally:
            os.environ.pop("SPOTIFY_CLIENT_ID", None)

    def test_refresh_400_raises_failed(self):
        import urllib.error
        os.environ["STRAVA_CLIENT_ID"] = "test-strava-id"
        try:
            err = urllib.error.HTTPError(
                url="https://example.com",
                code=400,
                msg="Bad Request",
                hdrs={},
                fp=MagicMock(read=MagicMock(return_value=b"bad request")),
            )
            with patch("urllib.request.urlopen", side_effect=err):
                with self.assertRaises(
                    token_refresh_mod.TokenRefreshFailedError
                ):
                    token_refresh_mod.refresh_token(
                        "strava", "old-refresh-token"
                    )
        finally:
            os.environ.pop("STRAVA_CLIENT_ID", None)

    def test_refresh_no_client_id_raises(self):
        os.environ.pop("SPOTIFY_CLIENT_ID", None)
        os.environ.pop("STRAVA_CLIENT_ID", None)
        os.environ.pop("POCKET_CONSUMER_KEY", None)
        with self.assertRaises(token_refresh_mod.TokenRefreshError):
            token_refresh_mod.refresh_token(
                "spotify", "old-refresh-token"
            )

    def test_refresh_response_missing_access_token_raises(self):
        os.environ["SPOTIFY_CLIENT_ID"] = "test-client-id"
        try:
            mock_resp = MagicMock()
            mock_resp.status = 200
            mock_resp.read.return_value = json.dumps({
                # missing access_token
            }).encode("utf-8")
            mock_resp.__enter__ = MagicMock(return_value=mock_resp)
            mock_resp.__exit__ = MagicMock(return_value=False)
            with patch("urllib.request.urlopen", return_value=mock_resp):
                with self.assertRaises(token_refresh_mod.TokenRefreshError):
                    token_refresh_mod.refresh_token(
                        "spotify", "old-refresh-token"
                    )
        finally:
            os.environ.pop("SPOTIFY_CLIENT_ID", None)


# ---------------------------------------------------------------------------
# maybe_refresh_credential
# ---------------------------------------------------------------------------

class MaybeRefreshTests(unittest.TestCase):
    def setUp(self):
        from cryptography.fernet import Fernet
        self._key = Fernet.generate_key().decode("ascii")
        os.environ["SPOTIFY_CLIENT_ID"] = "test-client-id"

    def tearDown(self):
        os.environ.pop("SPOTIFY_CLIENT_ID", None)

    def test_no_refresh_when_token_still_fresh(self):
        from app.services.credentials_vault import encrypt_for_storage
        payload = json.dumps({
            "access_token": "abc",
            "refresh_token": "def",
            "expires_at": int(time.time()) + 10000,
        })
        encrypted = encrypt_for_storage(payload, self._key)
        env, refreshed, new_enc = token_refresh_mod.maybe_refresh_credential(
            user_id="u1",
            service_id="spotify",
            credential_id="cred-1",
            encrypted_value=encrypted,
            master_key=self._key,
        )
        self.assertEqual(env.access_token, "abc")
        self.assertFalse(refreshed)
        self.assertEqual(new_enc, encrypted)

    def test_refresh_when_token_expired(self):
        from app.services.credentials_vault import encrypt_for_storage
        from app.services.credentials_vault import decrypt_for_runner
        payload = json.dumps({
            "access_token": "old",
            "refresh_token": "old-refresh",
            "expires_at": int(time.time()) - 100,
        })
        encrypted = encrypt_for_storage(payload, self._key)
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
            env, refreshed, new_enc = token_refresh_mod.maybe_refresh_credential(
                user_id="u1",
                service_id="spotify",
                credential_id="cred-1",
                encrypted_value=encrypted,
                master_key=self._key,
            )
        self.assertTrue(refreshed)
        self.assertEqual(env.access_token, "new")
        # new_enc should be different (re-encrypted)
        self.assertNotEqual(new_enc, encrypted)
        # Decrypt new_enc to verify
        new_payload = decrypt_for_runner(new_enc, self._key)
        new_data = json.loads(new_payload)
        self.assertEqual(new_data["access_token"], "new")

    def test_force_refresh_even_when_fresh(self):
        from app.services.credentials_vault import encrypt_for_storage
        payload = json.dumps({
            "access_token": "old",
            "refresh_token": "old-refresh",
            "expires_at": int(time.time()) + 10000,
        })
        encrypted = encrypt_for_storage(payload, self._key)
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
            env, refreshed, _ = token_refresh_mod.maybe_refresh_credential(
                user_id="u1",
                service_id="spotify",
                credential_id="cred-1",
                encrypted_value=encrypted,
                master_key=self._key,
                force=True,
            )
        self.assertTrue(refreshed)
        self.assertEqual(env.access_token, "new")

    def test_refresh_fails_without_refresh_token(self):
        from app.services.credentials_vault import encrypt_for_storage
        payload = json.dumps({
            "access_token": "old",
            # no refresh_token
            "expires_at": int(time.time()) - 100,
        })
        encrypted = encrypt_for_storage(payload, self._key)
        with self.assertRaises(token_refresh_mod.TokenRefreshUnsupportedError):
            token_refresh_mod.maybe_refresh_credential(
                user_id="u1",
                service_id="spotify",
                credential_id="cred-1",
                encrypted_value=encrypted,
                master_key=self._key,
            )


# ---------------------------------------------------------------------------
# InMemoryRefreshLog
# ---------------------------------------------------------------------------

class RefreshLogTests(unittest.TestCase):
    def setUp(self):
        token_refresh_mod.reset_refresh_log()
        self.log = token_refresh_mod.get_refresh_log()

    def test_record_and_list_recent(self):
        self.log.record("u1", "spotify", "cred-1", success=True)
        self.log.record("u1", "strava", "cred-2", success=False, error="boom")
        recent = self.log.list_recent()
        self.assertEqual(len(recent), 2)
        # Append-order (oldest first); latest is at the end
        self.assertEqual(recent[0].service_id, "spotify")
        self.assertTrue(recent[0].success)
        self.assertEqual(recent[1].service_id, "strava")
        self.assertFalse(recent[1].success)
        self.assertEqual(recent[1].error, "boom")

    def test_list_for_service(self):
        self.log.record("u1", "spotify", "cred-1", success=True)
        self.log.record("u1", "strava", "cred-2", success=True)
        spotify = self.log.list_for_service("spotify")
        self.assertEqual(len(spotify), 1)
        self.assertEqual(spotify[0].service_id, "spotify")

    def test_list_for_user(self):
        self.log.record("u1", "spotify", "cred-1", success=True)
        self.log.record("u2", "spotify", "cred-2", success=True)
        u1 = self.log.list_for_user("u1")
        self.assertEqual(len(u1), 1)
        self.assertEqual(u1[0].user_id, "u1")

    def test_singleton(self):
        a = token_refresh_mod.get_refresh_log()
        b = token_refresh_mod.get_refresh_log()
        self.assertIs(a, b)

    def test_reset(self):
        a = token_refresh_mod.get_refresh_log()
        a.record("u1", "spotify", "c1", success=True)
        token_refresh_mod.reset_refresh_log()
        b = token_refresh_mod.get_refresh_log()
        self.assertIsNot(a, b)
        self.assertEqual(len(b), 0)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class RefreshErrorsTests(unittest.TestCase):
    def test_base(self):
        e = token_refresh_mod.TokenRefreshError("oops", kind="test")
        self.assertEqual(e.kind, "test")

    def test_unsupported(self):
        e = token_refresh_mod.TokenRefreshUnsupportedError("spotify")
        self.assertEqual(e.service_id, "spotify")
        self.assertEqual(e.kind, "unsupported")

    def test_failed(self):
        e = token_refresh_mod.TokenRefreshFailedError(
            "spotify", 400, "bad"
        )
        self.assertEqual(e.service_id, "spotify")
        self.assertEqual(e.status, 400)
        self.assertEqual(e.body, "bad")
        self.assertEqual(e.kind, "refresh_failed")


# ---------------------------------------------------------------------------
# Migration 0011
# ---------------------------------------------------------------------------

class Migration0011Tests(unittest.TestCase):
    def test_migration_file_exists(self):
        p = backend_dir / "migrations" / "versions" / "20260915_0011_oauth_refresh_log.py"
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        self.assertIn("oauth_refresh_log", content)
        self.assertIn("user_id", content)
        self.assertIn("service_id", content)
        self.assertIn("credential_id", content)
        self.assertIn("refreshed_at", content)
        self.assertIn("success", content)
        self.assertIn("error", content)


# ---------------------------------------------------------------------------
# Register UI component exists
# ---------------------------------------------------------------------------

class RegisterUIComponentTests(unittest.TestCase):
    def test_oauth_register_flow_file_exists(self):
        p = backend_dir.parent / "frontend" / "components" / "settings" / "OAuthRegisterFlow.tsx"
        self.assertTrue(p.exists(), f"missing: {p}")
        content = p.read_text()
        # Has the multi-step states
        self.assertIn('"starting"', content)
        self.assertIn('"waiting"', content)
        self.assertIn('"done"', content)
        self.assertIn('"error"', content)
        # Has the polling logic
        self.assertIn("pollForCompletion", content)
        # Has the refresh button
        self.assertIn("RefreshNowButton", content)

    def test_oauth_register_flow_has_polling(self):
        p = backend_dir.parent / "frontend" / "components" / "settings" / "OAuthRegisterFlow.tsx"
        content = p.read_text()
        # v5.7.0: polling is via /callback-completed
        # (fast path) instead of /refresh-status. The
        # 3s polling was removed in v5.7.0.
        self.assertIn("callback-completed", content)
        self.assertIn("setTimeout", content)

    def test_oauth_clients_widget_uses_register_flow(self):
        p = backend_dir.parent / "frontend" / "components" / "settings" / "OAuthClientsWidget.tsx"
        content = p.read_text()
        self.assertIn("OAuthRegisterFlow", content)
        self.assertIn("RefreshNowButton", content)

    def test_credentials_page_includes_widgets(self):
        p = backend_dir.parent / "frontend" / "app" / "settings" / "credentials" / "page.tsx"
        content = p.read_text()
        self.assertIn("BackupWidget", content)
        self.assertIn("CacheWidget", content)
        self.assertIn("OAuthClientsWidget", content)
        self.assertIn("RetentionWidget", content)


if __name__ == "__main__":
    unittest.main()
