"""v5.3 tests for the backup module.

Covers:
- Tool detection (pg_dump / pg_restore)
- URL parsing (SQLAlchemy → libpq)
- Encryption (Fernet round-trip)
- Archive envelope (format version check, integrity)
- Manifest read/write
- Retention policy
- Status computation
- Errors
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
import unittest
from pathlib import Path


backend_dir = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


backup_mod = _load(
    "app.services.backup",
    backend_dir / "app" / "services" / "backup.py",
)


# ---------------------------------------------------------------------------
# Tool detection
# ---------------------------------------------------------------------------

class ToolDetectionTests(unittest.TestCase):
    def test_pg_dump_check(self):
        # Pure: returns a bool
        result = backup_mod.is_pg_dump_available()
        self.assertIsInstance(result, bool)

    def test_pg_restore_check(self):
        result = backup_mod.is_pg_restore_available()
        self.assertIsInstance(result, bool)


# ---------------------------------------------------------------------------
# URL parsing
# ---------------------------------------------------------------------------

class URLParsingTests(unittest.TestCase):
    def test_asyncpg_url(self):
        url = "postgresql+asyncpg://user:pass@host:5432/db"
        result = backup_mod._db_url_for_dump(url)
        self.assertEqual(result, "postgresql://user:pass@host:5432/db")

    def test_psycopg_url(self):
        url = "postgresql+psycopg2://user:pass@host/db"
        result = backup_mod._db_url_for_dump(url)
        self.assertEqual(result, "postgresql://user:pass@host/db")

    def test_plain_postgres_url(self):
        url = "postgresql://user:pass@host/db"
        result = backup_mod._db_url_for_dump(url)
        self.assertEqual(result, url)

    def test_url_with_port(self):
        url = "postgresql+asyncpg://u:p@h:1234/d"
        result = backup_mod._db_url_for_dump(url)
        self.assertEqual(result, "postgresql://u:p@h:1234/d")

    def test_password_redacted(self):
        url = "postgresql://user:secret@host/db"
        safe = backup_mod._db_url_safe_for_log(url)
        self.assertNotIn("secret", safe)
        self.assertIn("user", safe)
        self.assertIn("host", safe)


# ---------------------------------------------------------------------------
# Encryption round-trip
# ---------------------------------------------------------------------------

class EncryptionTests(unittest.TestCase):
    def setUp(self):
        # Generate a Fernet key for the tests
        from cryptography.fernet import Fernet
        self._key = Fernet.generate_key().decode("ascii")
        os.environ["BUTLER_BACKUP_KEY"] = self._key

    def tearDown(self):
        os.environ.pop("BUTLER_BACKUP_KEY", None)

    def test_fernet_round_trip(self):
        plaintext = b"hello world"
        encrypted = backup_mod._encrypt_with_fernet(plaintext, self._key)
        self.assertNotEqual(encrypted, plaintext)
        decrypted = backup_mod._decrypt_with_fernet(encrypted, self._key)
        self.assertEqual(decrypted, plaintext)

    def test_fernet_wrong_key_fails(self):
        plaintext = b"hello world"
        encrypted = backup_mod._encrypt_with_fernet(plaintext, self._key)
        from cryptography.fernet import Fernet
        wrong_key = Fernet.generate_key().decode("ascii")
        with self.assertRaises(backup_mod.BackupDecryptionError):
            backup_mod._decrypt_with_fernet(encrypted, wrong_key)


# ---------------------------------------------------------------------------
# Archive envelope
# ---------------------------------------------------------------------------

class ArchiveEnvelopeTests(unittest.TestCase):
    def setUp(self):
        from cryptography.fernet import Fernet
        self._key = Fernet.generate_key().decode("ascii")
        os.environ["BUTLER_BACKUP_KEY"] = self._key

    def tearDown(self):
        os.environ.pop("BUTLER_BACKUP_KEY", None)

    def test_build_archive_envelope_shape(self):
        archive = backup_mod._build_archive(
            archive_id="abc",
            plaintext=b"CREATE TABLE foo (id int);\n",
            source_database="postgresql://user@host/db",
            tables=("user_credentials",),
            pg_dump_version="pg_dump 15.0",
            butler_version="5.3.0",
        )
        envelope = json.loads(archive)
        self.assertEqual(envelope["format"], "butler_pg_dump_v1")
        self.assertEqual(envelope["version"], "5.3.0")
        self.assertIn("encrypted_blob", envelope)
        self.assertIn("metadata", envelope)

    def test_read_archive_validates_format(self, tmp_dir=None):
        from cryptography.fernet import Fernet
        # Write a valid archive
        archive = backup_mod._build_archive(
            archive_id="abc",
            plaintext=b"some data",
            source_database="postgresql://u@h/db",
            tables=(),
            pg_dump_version="pg_dump 15.0",
            butler_version="5.3.0",
        )
        # Parse it
        envelope = backup_mod._read_archive_format_check(archive) if hasattr(
            backup_mod, "_read_archive_format_check"
        ) else None
        # Use the full reader
        import io
        # Write to a temp file
        import tempfile
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=".json"
        ) as f:
            f.write(archive)
            tmp_path = Path(f.name)
        try:
            env = backup_mod._read_archive(tmp_path)
            self.assertEqual(env["format"], "butler_pg_dump_v1")
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_read_archive_rejects_bad_json(self, tmp_path_factory=None):
        import tempfile
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=".json"
        ) as f:
            f.write(b"not json at all")
            tmp_path = Path(f.name)
        try:
            with self.assertRaises(backup_mod.BackupIntegrityError):
                backup_mod._read_archive(tmp_path)
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_read_archive_rejects_wrong_format(self):
        import tempfile
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=".json"
        ) as f:
            envelope = {
                "format": "wrong_format",
                "version": "5.3.0",
                "metadata": {},
                "encrypted_blob": "00",
            }
            f.write(json.dumps(envelope).encode("utf-8"))
            tmp_path = Path(f.name)
        try:
            with self.assertRaises(backup_mod.BackupIntegrityError):
                backup_mod._read_archive(tmp_path)
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_read_archive_rejects_wrong_version(self):
        import tempfile
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=".json"
        ) as f:
            envelope = {
                "format": "butler_pg_dump_v1",
                "version": "0.0.1",  # wrong
                "metadata": {},
                "encrypted_blob": "00",
            }
            f.write(json.dumps(envelope).encode("utf-8"))
            tmp_path = Path(f.name)
        try:
            with self.assertRaises(backup_mod.BackupIntegrityError):
                backup_mod._read_archive(tmp_path)
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_read_archive_rejects_missing_fields(self):
        import tempfile
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=".json"
        ) as f:
            envelope = {
                "format": "butler_pg_dump_v1",
                "version": "5.3.0",
                # Missing metadata + encrypted_blob
            }
            f.write(json.dumps(envelope).encode("utf-8"))
            tmp_path = Path(f.name)
        try:
            with self.assertRaises(backup_mod.BackupIntegrityError):
                backup_mod._read_archive(tmp_path)
        finally:
            tmp_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------

class ManifestTests(unittest.TestCase):
    def test_read_empty_manifest(self, tmp_path=None):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            manifest = backup_mod._read_manifest(Path(d))
            self.assertEqual(manifest, {"archives": []})

    def test_update_manifest_adds_entry(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            meta = backup_mod.BackupMetadata(
                archive_id="abc",
                created_at=time.time(),
                source_database="postgresql://u@h/db",
                tables=("user_credentials",),
                size_bytes=1000,
                plaintext_size_bytes=5000,
                pg_dump_version="pg_dump 15.0",
                butler_version="5.3.0",
                format_version="5.3.0",
                note="test",
            )
            backup_mod._update_manifest(Path(d), meta)
            manifest = backup_mod._read_manifest(Path(d))
            self.assertEqual(len(manifest["archives"]), 1)
            self.assertEqual(manifest["archives"][0]["archive_id"], "abc")

    def test_update_manifest_inserts_at_top(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for i in range(3):
                meta = backup_mod.BackupMetadata(
                    archive_id=f"id-{i}",
                    created_at=time.time() + i,
                    source_database="postgresql://u@h/db",
                    tables=(),
                    size_bytes=100,
                    plaintext_size_bytes=500,
                    pg_dump_version="pg_dump 15.0",
                    butler_version="5.3.0",
                    format_version="5.3.0",
                )
                backup_mod._update_manifest(Path(d), meta)
            manifest = backup_mod._read_manifest(Path(d))
            # Newest first
            self.assertEqual(manifest["archives"][0]["archive_id"], "id-2")
            self.assertEqual(manifest["archives"][1]["archive_id"], "id-1")
            self.assertEqual(manifest["archives"][2]["archive_id"], "id-0")


# ---------------------------------------------------------------------------
# Retention
# ---------------------------------------------------------------------------

class RetentionTests(unittest.TestCase):
    def test_no_archives_keeps_nothing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            deleted = backup_mod.prune_old_backups(Path(d))
            self.assertEqual(deleted, [])

    def test_keeps_recent_within_daily(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            # 3 archives all within the last day
            now = time.time()
            for i in range(3):
                meta = backup_mod.BackupMetadata(
                    archive_id=f"id-{i}",
                    created_at=now - i * 100,  # 100s apart
                    source_database="postgresql://u@h/db",
                    tables=(),
                    size_bytes=100,
                    plaintext_size_bytes=500,
                    pg_dump_version="pg_dump 15.0",
                    butler_version="5.3.0",
                    format_version="5.3.0",
                )
                # Write the archive file too
                archive_path = Path(d) / f"backup-id-{i}.json"
                archive_path.write_text("{}")
                backup_mod._update_manifest(Path(d), meta)
            deleted = backup_mod.prune_old_backups(
                Path(d), retention={"daily": 7, "weekly": 4, "monthly": 3}
            )
            self.assertEqual(deleted, [])

    def test_prunes_old_archives(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            now = time.time()
            day = 86400
            # 1 recent, 1 from 10 days ago, 1 from 40 days ago
            ids = ["recent", "old-weekly", "too-old"]
            ages = [100, 10 * day, 40 * day]
            for aid, age in zip(ids, ages):
                meta = backup_mod.BackupMetadata(
                    archive_id=aid,
                    created_at=now - age,
                    source_database="postgresql://u@h/db",
                    tables=(),
                    size_bytes=100,
                    plaintext_size_bytes=500,
                    pg_dump_version="pg_dump 15.0",
                    butler_version="5.3.0",
                    format_version="5.3.0",
                )
                archive_path = Path(d) / f"backup-{aid}.json"
                archive_path.write_text("{}")
                backup_mod._update_manifest(Path(d), meta)
            # Default retention: 7 daily / 4 weekly / 3 monthly
            deleted = backup_mod.prune_old_backups(Path(d))
            # "too-old" is past 30 days; should be deleted
            # "old-weekly" is past 7 days but within 30; weekly bucket
            # depends on whether we already have weekly ones
            self.assertIn("too-old", deleted)


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

class StatusTests(unittest.TestCase):
    def test_status_empty(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            s = backup_mod.backup_status(Path(d))
            self.assertIsNone(s.last_backup)
            self.assertEqual(s.archive_count, 0)
            self.assertEqual(s.total_size_bytes, 0)

    def test_status_with_archives(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            now = time.time()
            for i in range(3):
                meta = backup_mod.BackupMetadata(
                    archive_id=f"id-{i}",
                    created_at=now - i * 100,
                    source_database="postgresql://u@h/db",
                    tables=("user_credentials",),
                    size_bytes=1000,
                    plaintext_size_bytes=5000,
                    pg_dump_version="pg_dump 15.0",
                    butler_version="5.3.0",
                    format_version="5.3.0",
                )
                backup_mod._update_manifest(Path(d), meta)
            s = backup_mod.backup_status(Path(d))
            self.assertEqual(s.archive_count, 3)
            self.assertEqual(s.total_size_bytes, 3000)
            self.assertIsNotNone(s.last_backup)
            self.assertEqual(s.last_backup.archive_id, "id-0")


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class BackupErrorsTests(unittest.TestCase):
    def test_backup_error_kind(self):
        e = backup_mod.BackupError("oops", kind="test")
        self.assertEqual(e.kind, "test")

    def test_not_found(self):
        e = backup_mod.BackupNotFoundError("xyz")
        self.assertEqual(e.archive_id, "xyz")
        self.assertEqual(e.kind, "not_found")

    def test_decryption_default_message(self):
        e = backup_mod.BackupDecryptionError()
        self.assertEqual(e.kind, "decrypt")
        self.assertIn("decryption", str(e).lower())

    def test_integrity_default_message(self):
        e = backup_mod.BackupIntegrityError()
        self.assertEqual(e.kind, "integrity")

    def test_pg_dump_missing_message(self):
        e = backup_mod.BackupPgDumpMissingError()
        self.assertEqual(e.kind, "missing_tool")
        self.assertIn("pg_dump", str(e))


# ---------------------------------------------------------------------------
# Backup without pg_dump (sandbox case)
# ---------------------------------------------------------------------------

class BackupWithoutPgDumpTests(unittest.TestCase):
    def test_backup_raises_when_pg_dump_missing(self):
        from cryptography.fernet import Fernet
        os.environ["BUTLER_BACKUP_KEY"] = Fernet.generate_key().decode()
        os.environ["DATABASE_URL"] = "postgresql://u:p@h:5432/d"
        # If pg_dump is NOT available, we expect BackupPgDumpMissingError
        if not backup_mod.is_pg_dump_available():
            import tempfile
            with tempfile.TemporaryDirectory() as d:
                with self.assertRaises(backup_mod.BackupError):
                    backup_mod.backup(
                        output_dir=Path(d),
                        database_url="postgresql://u:p@h:5432/d",
                        butler_version="5.3.0",
                    )
        else:
            self.skipTest("pg_dump is available; can't test missing case")
        os.environ.pop("BUTLER_BACKUP_KEY", None)
        os.environ.pop("DATABASE_URL", None)

    def test_backup_raises_when_no_key(self):
        # v5.5.0: the backup module falls back to the
        # credentials vault master key when BUTLER_BACKUP_KEY
        # is not set. So the test now needs to also clear
        # the vault by mocking the credentials store to
        # return no key.
        os.environ.pop("BUTLER_BACKUP_KEY", None)
        os.environ.pop("BUTLER_MASTER_KEY", None)
        # Mock the credentials store to return no master key
        from unittest.mock import MagicMock, patch
        mock_store = MagicMock()
        mock_store.ensure_master_key.return_value = ""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            with patch(
                "app.services.credentials_vault.get_credentials_store",
                return_value=mock_store,
            ):
                with self.assertRaises(backup_mod.BackupError) as cm:
                    backup_mod.backup(
                        output_dir=Path(d),
                        database_url="postgresql://u:p@h:5432/d",
                        butler_version="5.5.0",
                    )
                # When pg_dump is missing, kind is "missing_tool";
                # when present, the vault key fallback fails
                # first with "missing_key". Accept either.
                self.assertIn(
                    cm.exception.kind, ("missing_key", "missing_tool")
                )


if __name__ == "__main__":
    unittest.main()
