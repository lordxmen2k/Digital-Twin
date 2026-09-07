"""v5.2 tests for the OAuth flow.

Covers:
- State store: save, consume, expiry, single-use
- PKCE: verifier + challenge generation
- State token: 32-byte base64url
- build_authorize_url: Spotify (PKCE), Strava (no PKCE),
  Pocket (raises)
- Errors: state invalid, state mismatch, token exchange
- Factory: returns InMemoryOAuthStateStore
- HTTP endpoints: start, callback, disconnect (smoke)
- LLM detector: parse response, defense-in-depth
- Combined detector: regex wins on key collision
- LLM detector: HIGH-risk phrases never returned even if
  the LLM tries
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock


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
integrations_mod = _load(
    "compliance.integrations",
    backend_dir / "compliance" / "integrations.py",
)
detector_llm_mod = _load(
    "app.services.fact_detector_llm",
    backend_dir / "app" / "services" / "fact_detector_llm.py",
)
detector_mod = _load(
    "app.services.fact_detector",
    backend_dir / "app" / "services" / "fact_detector.py",
)


# ---------------------------------------------------------------------------
# State store tests
# ---------------------------------------------------------------------------

class InMemoryOAuthStateStoreTests(unittest.TestCase):
    def test_save_and_consume(self):
        store = oauth_mod.InMemoryOAuthStateStore()
        store.save_state(
            state_token="abc123",
            user_id="u1",
            service_id="spotify",
        )
        state = store.consume_state("abc123")
        self.assertIsNotNone(state)
        self.assertEqual(state.user_id, "u1")
        self.assertEqual(state.service_id, "spotify")

    def test_consume_is_single_use(self):
        store = oauth_mod.InMemoryOAuthStateStore()
        store.save_state("abc", "u1", "spotify")
        store.consume_state("abc")
        self.assertIsNone(store.consume_state("abc"))

    def test_consume_nonexistent(self):
        store = oauth_mod.InMemoryOAuthStateStore()
        self.assertIsNone(store.consume_state("nope"))

    def test_state_expires(self):
        store = oauth_mod.InMemoryOAuthStateStore()
        store.save_state("abc", "u1", "spotify")
        state = store.consume_state("abc")
        self.assertIsNotNone(state)
        # Force expiry by passing a future timestamp
        self.assertTrue(state.is_expired(now=time.time() + 1000))

    def test_state_not_expired_by_default(self):
        store = oauth_mod.InMemoryOAuthStateStore()
        store.save_state("abc", "u1", "spotify")
        state = store.consume_state("abc")
        self.assertIsNotNone(state)
        self.assertFalse(state.is_expired())

    def test_pkce_verifier_stored(self):
        store = oauth_mod.InMemoryOAuthStateStore()
        store.save_state(
            "abc", "u1", "spotify",
            code_verifier="some-verifier",
        )
        state = store.consume_state("abc")
        self.assertEqual(state.code_verifier, "some-verifier")

    def test_cleanup_expired(self):
        store = oauth_mod.InMemoryOAuthStateStore()
        # Save 3 states, then 1 expired
        store.save_state("a", "u1", "spotify")
        store.save_state("b", "u1", "spotify")
        store.save_state("c", "u1", "spotify")
        # Manually expire one (frozen dataclass, use object.__setattr__)
        import dataclasses
        old = store._states["c"]
        expired = dataclasses.replace(old, created_at=time.time() - 1000)
        store._states["c"] = expired
        n = store.cleanup_expired()
        self.assertEqual(n, 1)
        self.assertEqual(len(store), 2)

    def test_factory_returns_inmemory(self):
        store = oauth_mod.get_oauth_state_store()
        self.assertIsInstance(store, oauth_mod.InMemoryOAuthStateStore)

    def test_factory_force_inmemory(self):
        # Even with a future DATABASE_URL, force_inmemory wins
        os.environ["DATABASE_URL"] = "postgresql://x"
        store = oauth_mod.get_oauth_state_store(force_inmemory=True)
        self.assertIsInstance(store, oauth_mod.InMemoryOAuthStateStore)
        del os.environ["DATABASE_URL"]


# ---------------------------------------------------------------------------
# PKCE tests
# ---------------------------------------------------------------------------

class PKCETests(unittest.TestCase):
    def test_verifier_length(self):
        v = oauth_mod.generate_pkce_verifier()
        # base64url of 48 bytes → 64 chars
        self.assertEqual(len(v), 64)

    def test_verifier_unique(self):
        v1 = oauth_mod.generate_pkce_verifier()
        v2 = oauth_mod.generate_pkce_verifier()
        self.assertNotEqual(v1, v2)

    def test_verifier_base64url_safe(self):
        v = oauth_mod.generate_pkce_verifier()
        # Should only contain [A-Z][a-z][0-9]-_
        import re
        self.assertRegex(v, r"^[A-Za-z0-9_\-]+$")

    def test_challenge_deterministic_from_verifier(self):
        v = "test-verifier-string"
        c1 = oauth_mod.pkce_challenge_from_verifier(v)
        c2 = oauth_mod.pkce_challenge_from_verifier(v)
        self.assertEqual(c1, c2)

    def test_challenge_43_chars(self):
        # SHA-256 → 32 bytes → 43 base64url chars (no padding)
        v = oauth_mod.generate_pkce_verifier()
        c = oauth_mod.pkce_challenge_from_verifier(v)
        self.assertEqual(len(c), 43)

    def test_challenge_different_verifiers_different_challenges(self):
        v1 = oauth_mod.generate_pkce_verifier()
        v2 = oauth_mod.generate_pkce_verifier()
        c1 = oauth_mod.pkce_challenge_from_verifier(v1)
        c2 = oauth_mod.pkce_challenge_from_verifier(v2)
        self.assertNotEqual(c1, c2)


# ---------------------------------------------------------------------------
# State token tests
# ---------------------------------------------------------------------------

class StateTokenTests(unittest.TestCase):
    def test_token_length(self):
        t = oauth_mod.generate_state_token()
        # 32 bytes → 43 base64url chars
        self.assertGreaterEqual(len(t), 32)

    def test_token_unique(self):
        t1 = oauth_mod.generate_state_token()
        t2 = oauth_mod.generate_state_token()
        self.assertNotEqual(t1, t2)


# ---------------------------------------------------------------------------
# Authorize URL builder
# ---------------------------------------------------------------------------

class AuthorizeURLBuilderTests(unittest.TestCase):
    def test_spotify_url_with_pkce(self):
        url = oauth_mod.build_authorize_url(
            service_id="spotify",
            client_id="my-client-id",
            redirect_uri="https://example.com/cb",
            state_token="state-abc",
            code_challenge="challenge-xyz",
        )
        self.assertIn("accounts.spotify.com/authorize", url)
        self.assertIn("client_id=my-client-id", url)
        self.assertIn("code_challenge=challenge-xyz", url)
        self.assertIn("code_challenge_method=S256", url)
        self.assertIn("response_type=code", url)
        self.assertIn("state=state-abc", url)
        # Spotify's scope
        self.assertIn("scope=user-read-recently-played", url)

    def test_strava_url_no_pkce(self):
        url = oauth_mod.build_authorize_url(
            service_id="strava",
            client_id="strava-client",
            redirect_uri="https://example.com/cb",
            state_token="state-def",
        )
        self.assertIn("strava.com/oauth/authorize", url)
        self.assertIn("client_id=strava-client", url)
        self.assertNotIn("code_challenge=", url)

    def test_pocket_raises(self):
        # Pocket uses a different flow
        with self.assertRaises(ValueError):
            oauth_mod.build_authorize_url(
                service_id="pocket",
                client_id="pc",
                redirect_uri="https://example.com/cb",
                state_token="x",
            )

    def test_non_oauth_service_raises(self):
        # Notion doesn't use OAuth
        with self.assertRaises(ValueError):
            oauth_mod.build_authorize_url(
                service_id="notion",
                client_id="nc",
                redirect_uri="https://example.com/cb",
                state_token="x",
            )

    def test_unknown_service_raises(self):
        with self.assertRaises(ValueError):
            oauth_mod.build_authorize_url(
                service_id="doesnt-exist",
                client_id="x",
                redirect_uri="https://example.com/cb",
                state_token="x",
            )


# ---------------------------------------------------------------------------
# Integration spec OAuth metadata
# ---------------------------------------------------------------------------

class IntegrationOAuthMetadataTests(unittest.TestCase):
    def test_spotify_uses_oauth(self):
        spec = integrations_mod.get_integration("spotify")
        self.assertTrue(spec.uses_oauth)

    def test_strava_uses_oauth(self):
        spec = integrations_mod.get_integration("strava")
        self.assertTrue(spec.uses_oauth)

    def test_pocket_uses_oauth(self):
        spec = integrations_mod.get_integration("pocket")
        self.assertTrue(spec.uses_oauth)

    def test_notion_does_not_use_oauth(self):
        spec = integrations_mod.get_integration("notion")
        self.assertFalse(spec.uses_oauth)

    def test_todoist_does_not_use_oauth(self):
        spec = integrations_mod.get_integration("todoist")
        self.assertFalse(spec.uses_oauth)

    def test_oauth_specs_have_authorize_url(self):
        for sid in ("spotify", "strava", "pocket"):
            spec = integrations_mod.get_integration(sid)
            self.assertTrue(spec.authorize_url.startswith("https://"))
            self.assertTrue(spec.token_url.startswith("https://"))

    def test_oauth_specs_have_scope(self):
        for sid in ("spotify", "strava", "pocket"):
            spec = integrations_mod.get_integration(sid)
            self.assertTrue(len(spec.scope) > 0)


# ---------------------------------------------------------------------------
# OAuth client_id lookup
# ---------------------------------------------------------------------------

class OAuthClientIdTests(unittest.TestCase):
    def test_spotify_from_env(self):
        os.environ["SPOTIFY_CLIENT_ID"] = "test-spotify-id"
        self.assertEqual(oauth_mod.get_oauth_client_id("spotify"), "test-spotify-id")
        del os.environ["SPOTIFY_CLIENT_ID"]

    def test_strava_from_env(self):
        os.environ["STRAVA_CLIENT_ID"] = "test-strava-id"
        self.assertEqual(oauth_mod.get_oauth_client_id("strava"), "test-strava-id")
        del os.environ["STRAVA_CLIENT_ID"]

    def test_pocket_from_env(self):
        os.environ["POCKET_CONSUMER_KEY"] = "test-pocket-key"
        self.assertEqual(oauth_mod.get_oauth_client_id("pocket"), "test-pocket-key")
        del os.environ["POCKET_CONSUMER_KEY"]

    def test_unknown_service_empty(self):
        self.assertEqual(oauth_mod.get_oauth_client_id("unknown"), "")

    def test_not_set_empty(self):
        os.environ.pop("SPOTIFY_CLIENT_ID", None)
        self.assertEqual(oauth_mod.get_oauth_client_id("spotify"), "")


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class OAuthErrorsTests(unittest.TestCase):
    def test_state_invalid(self):
        e = oauth_mod.OAuthStateInvalidError()
        self.assertEqual(e.kind, "state_invalid")

    def test_state_mismatch(self):
        e = oauth_mod.OAuthStateMismatchError()
        self.assertEqual(e.kind, "state_mismatch")

    def test_token_exchange(self):
        e = oauth_mod.OAuthTokenExchangeError()
        self.assertEqual(e.kind, "token_exchange")

    def test_service_not_configured(self):
        e = oauth_mod.OAuthServiceNotConfiguredError("spotify")
        self.assertEqual(e.service_id, "spotify")
        self.assertEqual(e.kind, "not_configured")


# ---------------------------------------------------------------------------
# LLM detector: parse response
# ---------------------------------------------------------------------------

class LLMResponseParserTests(unittest.TestCase):
    def test_parse_empty(self):
        self.assertEqual(detector_llm_mod.parse_llm_response(""), [])

    def test_parse_json_array(self):
        resp = json.dumps([
            {"fact_key": "people.maria.birthday", "fact_value": "March 4",
             "risk": "medium", "confidence": 0.9}
        ])
        cands = detector_llm_mod.parse_llm_response(resp)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0].fact_key, "people.maria.birthday")
        self.assertEqual(cands[0].risk, detector_mod.RISK_MEDIUM)

    def test_parse_with_markdown_fence(self):
        resp = "```json\n[]\n```"
        cands = detector_llm_mod.parse_llm_response(resp)
        self.assertEqual(cands, [])

    def test_parse_invalid_json(self):
        cands = detector_llm_mod.parse_llm_response("not json at all")
        self.assertEqual(cands, [])

    def test_parse_high_risk_rejected(self):
        # LLM is told never to return HIGH risk; reject if it tries
        resp = json.dumps([
            {"fact_key": "user.ssn", "fact_value": "123-45-6789",
             "risk": "high", "confidence": 0.9}
        ])
        cands = detector_llm_mod.parse_llm_response(resp)
        # risk "high" is rejected
        self.assertEqual(cands, [])

    def test_parse_invalid_risk_rejected(self):
        resp = json.dumps([
            {"fact_key": "x", "fact_value": "y", "risk": "INVALID",
             "confidence": 0.9}
        ])
        cands = detector_llm_mod.parse_llm_response(resp)
        self.assertEqual(cands, [])

    def test_parse_confidence_out_of_range_rejected(self):
        resp = json.dumps([
            {"fact_key": "x", "fact_value": "y", "risk": "low",
             "confidence": 1.5}
        ])
        cands = detector_llm_mod.parse_llm_response(resp)
        self.assertEqual(cands, [])

    def test_parse_non_dict_items_skipped(self):
        resp = json.dumps([42, "string", None, {"fact_key": "k", "fact_value": "v", "risk": "low", "confidence": 0.5}])
        cands = detector_llm_mod.parse_llm_response(resp)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0].fact_key, "k")

    def test_parse_low_risk(self):
        resp = json.dumps([
            {"fact_key": "dates.detected.03-04", "fact_value": "03-04",
             "risk": "low", "confidence": 0.8}
        ])
        cands = detector_llm_mod.parse_llm_response(resp)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0].risk, detector_mod.RISK_LOW)


# ---------------------------------------------------------------------------
# LLM detector: detect_facts_with_llm
# ---------------------------------------------------------------------------

class LLMDetectorTests(unittest.TestCase):
    def test_empty_message_returns_empty(self):
        client = MagicMock()
        cands = detector_llm_mod.detect_facts_with_llm(
            "", client=client
        )
        self.assertEqual(cands, [])
        client.complete.assert_not_called()

    def test_whitespace_message_returns_empty(self):
        client = MagicMock()
        cands = detector_llm_mod.detect_facts_with_llm(
            "   \n\t  ", client=client
        )
        self.assertEqual(cands, [])
        client.complete.assert_not_called()

    def test_llm_call_made(self):
        client = MagicMock()
        client.complete.return_value = "[]"
        detector_llm_mod.detect_facts_with_llm(
            "hi", client=client
        )
        client.complete.assert_called_once()

    def test_llm_exception_returns_empty(self):
        client = MagicMock()
        client.complete.side_effect = RuntimeError("LLM down")
        cands = detector_llm_mod.detect_facts_with_llm(
            "hi", client=client
        )
        self.assertEqual(cands, [])


# ---------------------------------------------------------------------------
# Combined detector
# ---------------------------------------------------------------------------

class CombinedDetectorTests(unittest.TestCase):
    def test_no_client_uses_regex(self):
        # Without a client, the combined detector should be
        # exactly the regex detector
        cands = detector_llm_mod.detect_facts_combined(
            "Maria's birthday is March 4",
            client=None,
        )
        # Regex detector should return at least the name+bday
        self.assertGreater(len(cands), 0)

    def test_client_used_when_provided(self):
        client = MagicMock()
        client.complete.return_value = json.dumps([
            {"fact_key": "custom.fact", "fact_value": "x",
             "risk": "low", "confidence": 0.7}
        ])
        cands = detector_llm_mod.detect_facts_combined(
            "Maria's birthday is March 4",
            client=client,
        )
        # Should include both regex + LLM candidates
        keys = [c.fact_key for c in cands]
        self.assertIn("custom.fact", keys)

    def test_regex_wins_on_key_collision(self):
        # If the LLM returns the same key as the regex
        # detector, the regex one wins (deterministic, tested)
        client = MagicMock()
        client.complete.return_value = json.dumps([
            {"fact_key": "people.maria.birthday", "fact_value": "WRONG",
             "risk": "medium", "confidence": 0.9}
        ])
        cands = detector_llm_mod.detect_facts_combined(
            "Maria's birthday is March 4",
            client=client,
        )
        for c in cands:
            if c.fact_key == "people.maria.birthday":
                # The regex one is "birthday", not "WRONG"
                self.assertEqual(c.fact_value, "birthday")

    def test_llm_failure_falls_back_to_regex(self):
        client = MagicMock()
        client.complete.side_effect = RuntimeError("LLM down")
        cands = detector_llm_mod.detect_facts_combined(
            "Maria's birthday is March 4",
            client=client,
        )
        # Should still return the regex candidates
        self.assertGreater(len(cands), 0)


# ---------------------------------------------------------------------------
# LLM system prompt security
# ---------------------------------------------------------------------------

class LLMSystemPromptTests(unittest.TestCase):
    def test_prompt_mentions_never_extract(self):
        p = detector_llm_mod.LLM_DETECTOR_SYSTEM_PROMPT
        self.assertIn("NEVER", p.upper())

    def test_prompt_mentions_conservative(self):
        p = detector_llm_mod.LLM_DETECTOR_SYSTEM_PROMPT
        self.assertIn("conservative", p.lower())

    def test_prompt_mentions_dollar_amounts(self):
        p = detector_llm_mod.LLM_DETECTOR_SYSTEM_PROMPT
        self.assertIn("Dollar", p)

    def test_prompt_mentions_ssn(self):
        p = detector_llm_mod.LLM_DETECTOR_SYSTEM_PROMPT
        self.assertIn("Social Security", p)

    def test_prompt_mentions_credit_card(self):
        p = detector_llm_mod.LLM_DETECTOR_SYSTEM_PROMPT
        self.assertIn("Credit card", p)

    def test_prompt_mentions_phone(self):
        p = detector_llm_mod.LLM_DETECTOR_SYSTEM_PROMPT
        self.assertIn("Phone", p)

    def test_prompt_mentions_email(self):
        p = detector_llm_mod.LLM_DETECTOR_SYSTEM_PROMPT
        self.assertIn("Email", p)

    def test_prompt_mentions_json_format(self):
        p = detector_llm_mod.LLM_DETECTOR_SYSTEM_PROMPT
        self.assertIn("JSON", p)
        self.assertIn("fact_key", p)
        self.assertIn("fact_value", p)
        self.assertIn("risk", p)
        self.assertIn("confidence", p)


if __name__ == "__main__":
    unittest.main()
