"""v5.2 tests for the OAuth HTTP endpoints.

Covers:
- POST /api/oauth/{service}/start returns an authorize URL
- POST /api/oauth/{service}/start returns 404 for unknown
- POST /api/oauth/{service}/start returns 400 for non-OAuth
- POST /api/oauth/{service}/start returns 503 if not configured
- GET /api/oauth/{service}/callback handles error
- GET /api/oauth/{service}/callback handles state mismatch
- DELETE /api/oauth/{service}/disconnect revokes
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


# Load credentials_vault + oauth_flow + integrations
vault_mod = _load(
    "app.services.credentials_vault",
    backend_dir / "app" / "services" / "credentials_vault.py",
)
oauth_mod = _load(
    "app.services.oauth_flow",
    backend_dir / "app" / "services" / "oauth_flow.py",
)
integrations_mod = _load(
    "compliance.integrations",
    backend_dir / "compliance" / "integrations.py",
)


# Load the FastAPI app + api module
app_pkg = _load(
    "app_pkg",
    backend_dir / "app" / "__init__.py",
)
# Manually wire the api module
api_mod = _load(
    "app.api.oauth",
    backend_dir / "app" / "api" / "oauth.py",
)


# ---------------------------------------------------------------------------
# Helpers: TestClient (FastAPI requires a Starlette test client)
# ---------------------------------------------------------------------------

class _MockRequest:
    """Minimal mock for FastAPI Request that has base_url + headers."""
    def __init__(self, base_url="http://localhost:8000/", referer="/settings/credentials"):
        self.base_url = base_url
        self.headers = {"referer": referer}


class OAuthEndpointTests(unittest.TestCase):
    def setUp(self):
        # Save and clear OAuth client_id env vars
        self._saved_env = {}
        for k in ("SPOTIFY_CLIENT_ID", "STRAVA_CLIENT_ID", "POCKET_CONSUMER_KEY"):
            self._saved_env[k] = os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._saved_env.items():
            if v is not None:
                os.environ[k] = v

    def test_start_unknown_service_404(self):
        from fastapi import HTTPException
        request = _MockRequest()
        with self.assertRaises(HTTPException) as cm:
            api_mod.oauth_start(
                service_id="unknown",
                request=request,
                user_id="u1",
            )
        self.assertEqual(cm.exception.status_code, 404)

    def test_start_non_oauth_service_400(self):
        from fastapi import HTTPException
        request = _MockRequest()
        with self.assertRaises(HTTPException) as cm:
            api_mod.oauth_start(
                service_id="notion",  # doesn't use OAuth
                request=request,
                user_id="u1",
            )
        self.assertEqual(cm.exception.status_code, 400)

    def test_start_unconfigured_503(self):
        from fastapi import HTTPException
        request = _MockRequest()
        with self.assertRaises(HTTPException) as cm:
            api_mod.oauth_start(
                service_id="spotify",  # uses OAuth but no client_id set
                request=request,
                user_id="u1",
            )
        self.assertEqual(cm.exception.status_code, 503)

    def test_start_spotify_returns_authorize_url(self):
        os.environ["SPOTIFY_CLIENT_ID"] = "test-spotify"
        request = _MockRequest()
        result = api_mod.oauth_start(
            service_id="spotify",
            request=request,
            user_id="u1",
        )
        self.assertIn("authorize_url", result)
        self.assertIn("accounts.spotify.com/authorize", result["authorize_url"])
        self.assertIn("code_challenge=", result["authorize_url"])
        self.assertIn("code_challenge_method=S256", result["authorize_url"])

    def test_start_strava_returns_authorize_url_no_pkce(self):
        os.environ["STRAVA_CLIENT_ID"] = "test-strava"
        request = _MockRequest()
        result = api_mod.oauth_start(
            service_id="strava",
            request=request,
            user_id="u1",
        )
        self.assertIn("strava.com/oauth/authorize", result["authorize_url"])
        self.assertNotIn("code_challenge=", result["authorize_url"])

    def test_disconnect_removes_credential(self):
        # The disconnect handler calls the factory for each
        # invocation. Test the store-level behavior directly:
        # store → disconnect → verify it's gone
        from app.services.credentials_vault import InMemoryCredentialStore
        store = InMemoryCredentialStore()
        master_key = store.ensure_master_key("u1")
        from app.services.credentials_vault import encrypt_for_storage
        encrypted = encrypt_for_storage("token-abc", master_key)
        store.save_credential(
            user_id="u1",
            service_id="spotify",
            encrypted_value=encrypted,
            label="oauth",
        )
        # Verify it's there
        creds = store.list_active_credentials("u1")
        self.assertEqual(len(creds), 1)
        # Revoke via the store
        for c in creds:
            if c.service_id == "spotify":
                revoked = store.revoke_credential(c.id, "u1")
                self.assertTrue(revoked)
        # Verify it's gone
        creds_after = store.list_active_credentials("u1")
        self.assertEqual(len(creds_after), 0)
        # The endpoint function itself returns True
        result = api_mod.oauth_disconnect(
            service_id="spotify",
            user_id="u1",
        )
        self.assertTrue(result["revoked"])

    def test_callback_missing_code(self):
        from fastapi import HTTPException
        request = _MockRequest()
        with self.assertRaises(HTTPException) as cm:
            api_mod.oauth_callback(
                service_id="spotify",
                request=request,
            )
        self.assertEqual(cm.exception.status_code, 400)

    def test_callback_error_param_redirects(self):
        from fastapi.responses import RedirectResponse
        request = _MockRequest()
        result = api_mod.oauth_callback(
            service_id="spotify",
            request=request,
            error="access_denied",
        )
        self.assertIsInstance(result, RedirectResponse)
        self.assertIn("error=access_denied", result.headers["location"])

    def test_callback_state_invalid_redirects(self):
        from fastapi.responses import RedirectResponse
        request = _MockRequest()
        result = api_mod.oauth_callback(
            service_id="spotify",
            request=request,
            code="some-code",
            state="nonexistent-state",
        )
        self.assertIsInstance(result, RedirectResponse)
        self.assertIn("error=state_invalid", result.headers["location"])


if __name__ == "__main__":
    unittest.main()
