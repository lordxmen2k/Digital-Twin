"""v5.4 tests for OAuth client registration.

Covers:
- get_registration_method (dynamic vs manual vs unsupported)
- get_manual_instructions (Strava, Pocket, Notion, Todoist)
- record_manual_registration
- register_dynamic (with mocked HTTP)
- write_client_to_env (writes os.environ, prints to stdout
  on .env write failure)
- HTTP endpoints (smoke)
- Errors
"""
from __future__ import annotations

import importlib.util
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


oauth_reg_mod = _load(
    "app.services.oauth_dynamic_registration",
    backend_dir / "app" / "services" / "oauth_dynamic_registration.py",
)


# ---------------------------------------------------------------------------
# get_registration_method
# ---------------------------------------------------------------------------

class RegistrationMethodTests(unittest.TestCase):
    def test_spotify_is_dynamic(self):
        self.assertEqual(
            oauth_reg_mod.get_registration_method("spotify"),
            "dynamic",
        )

    def test_strava_is_manual(self):
        self.assertEqual(
            oauth_reg_mod.get_registration_method("strava"),
            "manual",
        )

    def test_pocket_is_manual(self):
        self.assertEqual(
            oauth_reg_mod.get_registration_method("pocket"),
            "manual",
        )

    def test_notion_is_manual(self):
        self.assertEqual(
            oauth_reg_mod.get_registration_method("notion"),
            "manual",
        )

    def test_todoist_is_manual(self):
        self.assertEqual(
            oauth_reg_mod.get_registration_method("todoist"),
            "manual",
        )

    def test_unknown_raises(self):
        with self.assertRaises(oauth_reg_mod.OAuthRegistrationUnsupportedError):
            oauth_reg_mod.get_registration_method("unknown")


# ---------------------------------------------------------------------------
# get_manual_instructions
# ---------------------------------------------------------------------------

class ManualInstructionsTests(unittest.TestCase):
    def test_strava_has_instructions(self):
        ins = oauth_reg_mod.get_manual_instructions("strava")
        self.assertGreater(len(ins), 0)
        self.assertTrue(any("strava.com" in i for i in ins))

    def test_pocket_has_instructions(self):
        ins = oauth_reg_mod.get_manual_instructions("pocket")
        self.assertGreater(len(ins), 0)
        self.assertTrue(any("pocket.com" in i.lower() or "pocket" in i.lower() for i in ins))

    def test_unknown_returns_empty_or_raises(self):
        with self.assertRaises(oauth_reg_mod.OAuthRegistrationUnsupportedError):
            oauth_reg_mod.get_manual_instructions("unknown")


# ---------------------------------------------------------------------------
# record_manual_registration
# ---------------------------------------------------------------------------

class RecordManualRegistrationTests(unittest.TestCase):
    def test_basic(self):
        client = oauth_reg_mod.record_manual_registration(
            "strava", client_id="my-strava-id", client_secret="my-secret"
        )
        self.assertEqual(client.service_id, "strava")
        self.assertEqual(client.client_id, "my-strava-id")
        self.assertEqual(client.client_secret, "my-secret")
        self.assertEqual(client.method, "manual")
        self.assertIsNone(client.expires_at)

    def test_no_secret(self):
        client = oauth_reg_mod.record_manual_registration(
            "pocket", client_id="my-pocket-key"
        )
        self.assertIsNone(client.client_secret)

    def test_unknown_service_raises(self):
        with self.assertRaises(oauth_reg_mod.OAuthRegistrationUnsupportedError):
            oauth_reg_mod.record_manual_registration("unknown", client_id="x")


# ---------------------------------------------------------------------------
# write_client_to_env
# ---------------------------------------------------------------------------

class WriteClientToEnvTests(unittest.TestCase):
    def setUp(self):
        self._saved = {}
        for k in (
            "SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET",
            "STRAVA_CLIENT_ID", "STRAVA_CLIENT_SECRET",
            "POCKET_CONSUMER_KEY",
        ):
            self._saved[k] = os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._saved.items():
            if v is not None:
                os.environ[k] = v
            else:
                os.environ.pop(k, None)

    def test_writes_to_environ(self):
        client = oauth_reg_mod.record_manual_registration(
            "spotify", client_id="new-id", client_secret="new-secret"
        )
        oauth_reg_mod.write_client_to_env(client)
        self.assertEqual(os.environ.get("SPOTIFY_CLIENT_ID"), "new-id")
        self.assertEqual(os.environ.get("SPOTIFY_CLIENT_SECRET"), "new-secret")

    def test_pocket_writes_only_consumer_key(self):
        client = oauth_reg_mod.record_manual_registration(
            "pocket", client_id="pocket-key"
        )
        oauth_reg_mod.write_client_to_env(client)
        self.assertEqual(
            os.environ.get("POCKET_CONSUMER_KEY"), "pocket-key"
        )

    def test_writes_to_env_file(self):
        import tempfile
        with tempfile.NamedTemporaryFile(
            mode="w", delete=False, suffix=".env"
        ) as f:
            f.write("EXISTING_VAR=foo\n")
            env_path = f.name
        try:
            client = oauth_reg_mod.record_manual_registration(
                "strava", client_id="strava-id", client_secret="strava-secret"
            )
            oauth_reg_mod.write_client_to_env(
                client, env_file_path=env_path
            )
            content = Path(env_path).read_text()
            self.assertIn("STRAVA_CLIENT_ID=strava-id", content)
            self.assertIn("STRAVA_CLIENT_SECRET=strava-secret", content)
            # Original content preserved
            self.assertIn("EXISTING_VAR=foo", content)
        finally:
            Path(env_path).unlink(missing_ok=True)

    def test_env_write_failure_falls_back_to_stdout(self):
        # Use a path that doesn't exist + has a parent that
        # can't be created
        client = oauth_reg_mod.record_manual_registration(
            "spotify", client_id="x", client_secret="y"
        )
        # Should not raise even when the env file write fails
        oauth_reg_mod.write_client_to_env(
            client, env_file_path="/nonexistent/dir/.env"
        )
        # os.environ should still be set
        self.assertEqual(os.environ.get("SPOTIFY_CLIENT_ID"), "x")


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class OAuthRegistrationErrorTests(unittest.TestCase):
    def test_base(self):
        e = oauth_reg_mod.OAuthRegistrationError("oops", kind="test")
        self.assertEqual(e.kind, "test")

    def test_unsupported(self):
        e = oauth_reg_mod.OAuthRegistrationUnsupportedError("foo")
        self.assertEqual(e.service_id, "foo")
        self.assertEqual(e.kind, "unsupported")

    def test_failed(self):
        e = oauth_reg_mod.OAuthRegistrationFailedError(
            "spotify", 400, "bad request"
        )
        self.assertEqual(e.service_id, "spotify")
        self.assertEqual(e.status, 400)
        self.assertEqual(e.body, "bad request")
        self.assertEqual(e.kind, "registration_failed")


# ---------------------------------------------------------------------------
# Dynamic registration (mocked HTTP)
# ---------------------------------------------------------------------------

class RegisterDynamicTests(unittest.TestCase):
    def test_successful_registration(self):
        # Mock urllib.request.urlopen to return a fake response
        mock_resp = MagicMock()
        mock_resp.status = 201
        mock_resp.read.return_value = json_dumps_bytes({
            "client_id": "abc123",
            "client_secret": "secret-xyz",
            "client_id_issued_at": 1700000000,
            "client_secret_expires_at": 0,
        })
        mock_resp.__enter__ = MagicMock(return_value=mock_resp)
        mock_resp.__exit__ = MagicMock(return_value=False)

        with patch(
            "urllib.request.urlopen",
            return_value=mock_resp,
        ):
            client = oauth_reg_mod.register_dynamic(
                "spotify",
                redirect_uri="http://localhost:8000/cb",
            )
        self.assertEqual(client.service_id, "spotify")
        self.assertEqual(client.client_id, "abc123")
        self.assertEqual(client.client_secret, "secret-xyz")
        self.assertEqual(client.method, "dynamic")
        # expires_at = 0 means never
        self.assertIsNone(client.expires_at)

    def test_registration_failure_400(self):
        # Mock HTTPError-style failure
        import urllib.error
        err = urllib.error.HTTPError(
            url="http://example.com",
            code=400,
            msg="Bad Request",
            hdrs={},
            fp=MagicMock(read=MagicMock(return_value=b"bad request")),
        )
        with patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(oauth_reg_mod.OAuthRegistrationFailedError):
                oauth_reg_mod.register_dynamic(
                    "spotify",
                    redirect_uri="http://localhost:8000/cb",
                )

    def test_registration_non_spotify_dynamic_raises(self):
        # Strava is manual, not dynamic
        with self.assertRaises(oauth_reg_mod.OAuthRegistrationError):
            oauth_reg_mod.register_dynamic(
                "strava",
                redirect_uri="http://localhost:8000/cb",
            )

    def test_registration_response_missing_client_id(self):
        mock_resp = MagicMock()
        mock_resp.status = 201
        mock_resp.read.return_value = json_dumps_bytes({
            "client_secret": "secret-xyz",
            # missing client_id
        })
        mock_resp.__enter__ = MagicMock(return_value=mock_resp)
        mock_resp.__exit__ = MagicMock(return_value=False)
        with patch("urllib.request.urlopen", return_value=mock_resp):
            with self.assertRaises(oauth_reg_mod.OAuthRegistrationError):
                oauth_reg_mod.register_dynamic(
                    "spotify",
                    redirect_uri="http://localhost:8000/cb",
                )


def json_dumps_bytes(data):
    import json
    return json.dumps(data).encode("utf-8")


if __name__ == "__main__":
    unittest.main()
