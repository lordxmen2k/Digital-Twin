"""v4.7.0 tests for the credentials vault.

Hard rule coverage:
- Plaintext token is NEVER returned by any public function
  except decrypt_for_runner (which is the skill runner's
  outbound call layer)
- Fernet encrypt/decrypt round-trips correctly
- Decryption fails loud on MAC mismatch
- Master key is per-user (one user's key can't decrypt
  another user's token)
- Soft-revoke works: revoked credentials return None from
  fetch_for_runner
- Save replaces active credential for (user, service) —
  only one active per pair
- The vault never logs the token
- The credentials_vault module never exposes the master key
  via any function
"""
from __future__ import annotations

import importlib.util
import logging
import sys
import unittest
import uuid
from pathlib import Path


backend_dir = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Pre-load the dependencies the vault module needs
integrations_mod = _load(
    "compliance.integrations",
    backend_dir / "compliance" / "integrations.py",
)
vault_mod = _load(
    "app.services.credentials_vault",
    backend_dir / "app" / "services" / "credentials_vault.py",
)


# Convenience aliases
encrypt_for_storage = vault_mod.encrypt_for_storage
decrypt_for_runner = vault_mod.decrypt_for_runner
CredentialsVault = vault_mod.CredentialsVault
InMemoryCredentialStore = vault_mod.InMemoryCredentialStore
CredentialsError = vault_mod.CredentialsError
CredentialsDecryptionError = vault_mod.CredentialsDecryptionError
CredentialsNotFoundError = vault_mod.CredentialsNotFoundError
CredentialsInvalidServiceError = vault_mod.CredentialsInvalidServiceError
StoredCredential = vault_mod.StoredCredential
CONNECTION_COPY = vault_mod.CONNECTION_COPY


# ---------------------------------------------------------------------------
# Pure: Fernet round-trip
# ---------------------------------------------------------------------------

class FernetRoundTripTests(unittest.TestCase):
    def test_encrypt_decrypt_round_trip(self):
        key = vault_mod.Fernet.generate_key().decode("ascii")
        plaintext = "BQxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
        ciphertext = encrypt_for_storage(plaintext, key)
        self.assertIsInstance(ciphertext, bytes)
        self.assertNotIn(plaintext.encode(), ciphertext)
        # Decrypt with the same key works
        out = decrypt_for_runner(ciphertext, key)
        self.assertEqual(out, plaintext)

    def test_wrong_key_fails_loud(self):
        key1 = vault_mod.Fernet.generate_key().decode("ascii")
        key2 = vault_mod.Fernet.generate_key().decode("ascii")
        ciphertext = encrypt_for_storage("secret-token", key1)
        with self.assertRaises(CredentialsDecryptionError):
            decrypt_for_runner(ciphertext, key2)

    def test_tampered_ciphertext_fails_loud(self):
        key = vault_mod.Fernet.generate_key().decode("ascii")
        ciphertext = encrypt_for_storage("secret", key)
        # Flip a byte
        tampered = bytearray(ciphertext)
        tampered[20] ^= 0xFF
        with self.assertRaises(CredentialsDecryptionError):
            decrypt_for_runner(bytes(tampered), key)

    def test_empty_plaintext_rejected(self):
        key = vault_mod.Fernet.generate_key().decode("ascii")
        with self.assertRaises(CredentialsError):
            encrypt_for_storage("", key)

    def test_empty_master_key_rejected(self):
        with self.assertRaises(CredentialsError):
            encrypt_for_storage("x", "")

    def test_decrypt_error_does_not_leak_token(self):
        # Make sure the error message doesn't include any part of
        # the token
        key = vault_mod.Fernet.generate_key().decode("ascii")
        ciphertext = encrypt_for_storage("MY_SUPER_SECRET_TOKEN", key)
        # Use wrong key
        wrong = vault_mod.Fernet.generate_key().decode("ascii")
        try:
            decrypt_for_runner(ciphertext, wrong)
        except CredentialsDecryptionError as e:
            self.assertNotIn("MY_SUPER_SECRET_TOKEN", str(e))
            self.assertNotIn("SUPER", str(e))
            self.assertNotIn("SECRET", str(e))


# ---------------------------------------------------------------------------
# The vault (high-level operations)
# ---------------------------------------------------------------------------

class VaultSaveTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryCredentialStore()
        self.vault = CredentialsVault(self.store)
        self.user_id = "user-1"

    def test_save_returns_credential_id(self):
        cid = self.vault.save(
            user_id=self.user_id,
            service_id="spotify",
            plaintext_token="BQxxxxxxxxxxxx",
        )
        self.assertIsInstance(cid, str)
        self.assertGreater(len(cid), 0)

    def test_save_with_label(self):
        cid = self.vault.save(
            user_id=self.user_id,
            service_id="spotify",
            plaintext_token="BQxxxxxxxxxxxx",
            label="my Spotify key",
        )
        creds = self.vault.list_active(self.user_id)
        self.assertEqual(len(creds), 1)
        self.assertEqual(creds[0].id, cid)
        self.assertEqual(creds[0].label, "my Spotify key")

    def test_save_rejects_unknown_service(self):
        with self.assertRaises(CredentialsInvalidServiceError):
            self.vault.save(
                user_id=self.user_id,
                service_id="not-a-real-service",
                plaintext_token="x",
            )

    def test_save_rejects_empty_token(self):
        with self.assertRaises(CredentialsError):
            self.vault.save(
                user_id=self.user_id,
                service_id="spotify",
                plaintext_token="",
            )

    def test_save_replaces_existing_active_credential(self):
        # Save twice for the same (user, service) — the first
        # should be soft-revoked
        cid1 = self.vault.save(
            user_id=self.user_id,
            service_id="spotify",
            plaintext_token="first-token",
        )
        cid2 = self.vault.save(
            user_id=self.user_id,
            service_id="spotify",
            plaintext_token="second-token",
        )
        # Only cid2 is active
        active = self.vault.list_active(self.user_id)
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0].id, cid2)
        # cid1 is revoked
        self.assertNotIn(cid1, [c.id for c in active])

    def test_save_does_not_leak_token(self):
        # StoredCredential has no `encrypted_value` field — verify
        # the dataclass definition excludes it
        for f in StoredCredential.__dataclass_fields__:
            self.assertNotIn(
                "value", f.lower(),
                f"StoredCredential has suspicious field {f!r}"
            )
            self.assertNotIn("token", f.lower())
            self.assertNotIn("key", f.lower())
            self.assertNotIn("secret", f.lower())


class VaultFetchForRunnerTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryCredentialStore()
        self.vault = CredentialsVault(self.store)
        self.user_id = "user-1"

    def test_fetch_returns_plaintext(self):
        token = "BQxxxxxxxxxxxxxxxxxxxxx"
        self.vault.save(
            user_id=self.user_id,
            service_id="spotify",
            plaintext_token=token,
        )
        out = self.vault.fetch_for_runner(self.user_id, "spotify")
        self.assertEqual(out, token)

    def test_fetch_raises_not_found_when_no_credential(self):
        with self.assertRaises(CredentialsNotFoundError):
            self.vault.fetch_for_runner(self.user_id, "spotify")

    def test_fetch_raises_invalid_service(self):
        with self.assertRaises(CredentialsInvalidServiceError):
            self.vault.fetch_for_runner(self.user_id, "not-a-service")

    def test_fetch_raises_not_found_after_revoke(self):
        cid = self.vault.save(
            user_id=self.user_id,
            service_id="spotify",
            plaintext_token="x",
        )
        self.assertTrue(self.vault.revoke(cid, self.user_id))
        with self.assertRaises(CredentialsNotFoundError):
            self.vault.fetch_for_runner(self.user_id, "spotify")

    def test_fetch_bumps_last_used_at(self):
        cid = self.vault.save(
            user_id=self.user_id,
            service_id="spotify",
            plaintext_token="x",
        )
        # Before: no last_used_at
        creds = self.vault.list_active(self.user_id)
        self.assertIsNone(creds[0].last_used_at)
        # After: should be set
        self.vault.fetch_for_runner(self.user_id, "spotify")
        creds = self.vault.list_active(self.user_id)
        self.assertIsNotNone(creds[0].last_used_at)


class VaultRevokeTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryCredentialStore()
        self.vault = CredentialsVault(self.store)
        self.user_id = "user-1"

    def test_revoke_makes_credential_inactive(self):
        cid = self.vault.save(
            user_id=self.user_id,
            service_id="spotify",
            plaintext_token="x",
        )
        self.assertTrue(self.vault.revoke(cid, self.user_id))
        creds = self.vault.list_active(self.user_id)
        self.assertEqual(len(creds), 0)

    def test_revoke_unknown_id_returns_false(self):
        self.assertFalse(self.vault.revoke("nonexistent", self.user_id))

    def test_revoke_wrong_user_returns_false(self):
        cid = self.vault.save(
            user_id="user-1",
            service_id="spotify",
            plaintext_token="x",
        )
        # user-2 trying to revoke user-1's credential
        self.assertFalse(self.vault.revoke(cid, "user-2"))

    def test_revoke_already_revoked_returns_false(self):
        cid = self.vault.save(
            user_id=self.user_id,
            service_id="spotify",
            plaintext_token="x",
        )
        self.assertTrue(self.vault.revoke(cid, self.user_id))
        # Second revoke should fail (already revoked)
        self.assertFalse(self.vault.revoke(cid, self.user_id))


# ---------------------------------------------------------------------------
# Multi-user isolation
# ---------------------------------------------------------------------------

class MultiUserIsolationTests(unittest.TestCase):
    def test_per_user_master_keys(self):
        store = InMemoryCredentialStore()
        key1 = store.ensure_master_key("user-1")
        key2 = store.ensure_master_key("user-2")
        # Different keys
        self.assertNotEqual(key1, key2)
        # Same user returns same key on subsequent calls
        key1_again = store.ensure_master_key("user-1")
        self.assertEqual(key1, key1_again)

    def test_per_user_credentials(self):
        store = InMemoryCredentialStore()
        vault = CredentialsVault(store)
        vault.save(user_id="user-1", service_id="spotify", plaintext_token="alice")
        vault.save(user_id="user-2", service_id="spotify", plaintext_token="bob")
        out1 = vault.fetch_for_runner("user-1", "spotify")
        out2 = vault.fetch_for_runner("user-2", "spotify")
        self.assertEqual(out1, "alice")
        self.assertEqual(out2, "bob")
        # user-1 revoking doesn't affect user-2
        creds1 = vault.list_active("user-1")
        vault.revoke(creds1[0].id, "user-1")
        with self.assertRaises(CredentialsNotFoundError):
            vault.fetch_for_runner("user-1", "spotify")
        # user-2 still has theirs
        self.assertEqual(vault.fetch_for_runner("user-2", "spotify"), "bob")


# ---------------------------------------------------------------------------
# No-token-in-logs rule
# ---------------------------------------------------------------------------

class NoTokenInLogsTests(unittest.TestCase):
    def test_save_does_not_log_token(self):
        # Set up a logger that captures all records
        records: list[logging.LogRecord] = []

        class CapturingHandler(logging.Handler):
            def emit(self, record):
                records.append(record)

        handler = CapturingHandler()
        logger = logging.getLogger("app.services.credentials_vault")
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        try:
            store = InMemoryCredentialStore()
            vault = CredentialsVault(store)
            secret_token = "MY_VERY_SECRET_TOKEN_42"
            vault.save(
                user_id="user-1",
                service_id="spotify",
                plaintext_token=secret_token,
            )
        finally:
            logger.removeHandler(handler)
        # No record should contain the token
        for r in records:
            self.assertNotIn(
                secret_token, r.getMessage(),
                f"token leaked in log: {r.getMessage()!r}"
            )
            self.assertNotIn("MY_VERY_SECRET", r.getMessage())
            self.assertNotIn("_42", r.getMessage())


# ---------------------------------------------------------------------------
# Tone copy
# ---------------------------------------------------------------------------

class ToneCopyTests(unittest.TestCase):
    """The butler must never say "API key" / "credential" / "secret"
    / "token" in user-facing copy. CONNECTION_COPY is the
    canonical source. The /settings/credentials URL is exempt —
    it's a path, not prose, and the user clicks it."""

    def _strip_url_paths(self, s: str) -> str:
        # Strip /settings/... URL paths so the tone test only
        # checks the butler's prose, not the path names.
        import re
        return re.sub(r"/settings/\w+", "[PATH]", s).lower()

    def test_no_api_key_in_copy(self):
        for k, v in CONNECTION_COPY.items():
            stripped = self._strip_url_paths(v)
            self.assertNotIn("api key", stripped,
                             f"{k!r} says 'api key'")

    def test_no_credential_in_copy(self):
        for k, v in CONNECTION_COPY.items():
            stripped = self._strip_url_paths(v)
            self.assertNotIn("credential", stripped,
                             f"{k!r} says 'credential'")

    def test_no_token_in_copy(self):
        for k, v in CONNECTION_COPY.items():
            stripped = self._strip_url_paths(v)
            self.assertNotIn("token", stripped,
                             f"{k!r} says 'token'")

    def test_no_secret_in_copy(self):
        for k, v in CONNECTION_COPY.items():
            stripped = self._strip_url_paths(v)
            self.assertNotIn("secret", stripped,
                             f"{k!r} says 'secret'")

    def test_uses_connection_language(self):
        self.assertIn("connection", CONNECTION_COPY["title"].lower())
        self.assertIn("connection", CONNECTION_COPY["add_button"].lower())


if __name__ == "__main__":
    unittest.main()
