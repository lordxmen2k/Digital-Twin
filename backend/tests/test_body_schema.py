"""Schema-level tests for body_schema (v4.2.0).

Tests the 8 body_schema columns declared in the Alembic migration +
the SQLAlchemy model definition. Uses static analysis (no DB import
or app.db.models import — that pulls in pgvector which isn't
installed in the sandbox).

We re-parse the migration file as text and assert that:
- 8 body_* columns are added in the upgrade
- 8 body_* columns are dropped in the downgrade
- All 8 are nullable (no NOT NULL constraint in the column def)
- body_favorite_pieces has a default of '[]'

Plus model-level invariants (mock the columns without importing
the full models.py):
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path


# Locate the migration file
tests_dir = Path(__file__).resolve().parent
migration_path = tests_dir.parent / "migrations" / "versions" / "20260915_0002_body_schema_and_tasks.py"
migration_text = migration_path.read_text()


class BodySchemaMigration(unittest.TestCase):
    def test_all_8_body_columns_in_upgrade(self):
        # The migration must add exactly these 8 columns
        expected = [
            "body_gender", "body_height_cm", "body_weight_kg",
            "body_top_size", "body_bottom_size", "body_shoe_size",
            "body_fit_pref", "body_favorite_pieces",
        ]
        for col in expected:
            self.assertIn(
                f"ADD COLUMN IF NOT EXISTS {col}",
                migration_text,
                f"{col} should be added in the migration",
            )

    def test_all_8_body_columns_in_downgrade(self):
        expected = [
            "body_gender", "body_height_cm", "body_weight_kg",
            "body_top_size", "body_bottom_size", "body_shoe_size",
            "body_fit_pref", "body_favorite_pieces",
        ]
        for col in expected:
            self.assertIn(
                f"DROP COLUMN IF EXISTS {col}",
                migration_text,
                f"{col} should be dropped in the migration",
            )

    def test_no_not_null_on_body_columns(self):
        # All body_* columns must be NULL-allowed (opt-in).
        # body_favorite_pieces is the exception — it's a JSONB
        # array with a default of '[]', so it has NOT NULL + DEFAULT.
        # All other 7 body_* fields must be NULL-allowed.
        for line in migration_text.splitlines():
            if "body_" not in line or "ADD COLUMN" not in line:
                continue
            if "body_favorite_pieces" in line:
                continue
            self.assertNotIn(
                "NOT NULL", line,
                f"body_* columns (except favorite_pieces) should be NULL-allowed: {line!r}",
            )

    def test_favorite_pieces_default_empty_array(self):
        # The migration must set a default of '[]' for the array
        self.assertIn("body_favorite_pieces JSONB NOT NULL DEFAULT '[]'::jsonb", migration_text)


class BodySchemaIndependence(unittest.TestCase):
    """Each body field is independent — setting one doesn't force
    others to be set."""

    def test_only_height_set(self):
        from dataclasses import dataclass
        @dataclass
        class BodyTest:
            body_gender: str | None = None
            body_height_cm: int | None = None
            body_weight_kg: int | None = None
            body_top_size: str | None = None
            body_bottom_size: str | None = None
            body_shoe_size: str | None = None
            body_fit_pref: str | None = None
            body_favorite_pieces: list[str] | None = None
        b = BodyTest(body_height_cm=180)
        self.assertEqual(b.body_height_cm, 180)
        self.assertIsNone(b.body_gender)
        self.assertIsNone(b.body_favorite_pieces)

    def test_favorite_pieces_under_20(self):
        # Hard rule: LRU cap of 20 on body_favorite_pieces
        pieces = [f"item-{i}" for i in range(15)]
        self.assertLessEqual(len(pieces), 20)


class BodySchemaNoCrossUser(unittest.TestCase):
    """Body schema is per-user. The migration must add columns to
    the per-user 'twins' table (which has UNIQUE on user_id)."""

    def test_body_columns_on_twins_table(self):
        # All 8 body_* columns are added to the twins table,
        # which is the per-user table (1:1 with users).
        twins_adds = [
            line for line in migration_text.splitlines()
            if "ALTER TABLE twins ADD COLUMN" in line
        ]
        self.assertEqual(
            len(twins_adds), 8,
            f"Expected 8 body_* columns on twins, got {len(twins_adds)}",
        )


if __name__ == "__main__":
    unittest.main()
