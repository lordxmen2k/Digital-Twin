"""Unit tests for the v4.4.0 movie-recommendation skill + persona fields.

Verifies:
- The skill loads cleanly
- The new v4.4.0 requires_user_context types (streaming_services,
  genre_preferences, rideshare_preference, home_location) are valid
- The flow-style list parser handles inline [a, b] syntax
- The new migration adds the right columns
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))


class SkillLoaderExtensionTests(unittest.TestCase):
    def setUp(self):
        # Make sure no stale state from other tests
        from app.services import skill_loader
        skill_loader.SKILL_REGISTRY = {}
        skill_loader._loaded_paths = set()

    def test_all_10_skills_load(self):
        # v4.1.0: 3 (fridge-recipe, morning-brief, event-outfit)
        # v4.4.0: +1 (movie-recommendation)
        # v4.5.0: +1 (large-purchase-cooldown)
        # v4.7.0: +5 (spotify-mood, strava-activity, notion-recall,
        #              todoist-tasks, pocket-read-later)
        from pathlib import Path
        from app.services.skill_loader import load_all, all_skills
        load_all(Path(backend_dir / "app" / "skills"))
        loaded = sorted(s.spec.name for s in all_skills())
        self.assertEqual(
            loaded,
            [
                "event-outfit",
                "fridge-recipe",
                "large-purchase-cooldown",
                "morning-brief",
                "movie-recommendation",
                "notion-recall",
                "pocket-read-later",
                "spotify-mood",
                "strava-activity",
                "todoist-tasks",
            ],
        )

    def test_movie_recommendation_skill_loads(self):
        from pathlib import Path
        from app.services.skill_loader import load_all, get
        load_all(Path(backend_dir / "app" / "skills"))
        m = get("movie-recommendation")
        self.assertIsNotNone(m)
        self.assertEqual(m.spec.name, "movie-recommendation")
        self.assertIn("streaming_services", m.spec.requires_user_context)
        self.assertIn("genre_preferences", m.spec.requires_user_context)
        self.assertEqual(m.spec.category, "entertainment")
        self.assertIsNone(m.spec.sensitive_domain)
        # Cost cap sane
        self.assertLessEqual(m.spec.cost_estimate["max_usd"], 1.0)

    def test_event_outfit_uses_valid_context(self):
        from pathlib import Path
        from app.services.skill_loader import load_all, get
        load_all(Path(backend_dir / "app" / "skills"))
        eo = get("event-outfit")
        self.assertIn("body_schema", eo.spec.requires_user_context)
        self.assertIn("events", eo.spec.requires_user_context)


class FlowStyleListParserTests(unittest.TestCase):
    def test_simple_inline_list(self):
        from app.skills.loader_helpers import _parse_simple_yaml
        out = _parse_simple_yaml("requires_user_context: [body_schema, events]")
        self.assertEqual(out["requires_user_context"], ["body_schema", "events"])

    def test_inline_list_with_three_items(self):
        from app.skills.loader_helpers import _parse_simple_yaml
        out = _parse_simple_yaml(
            "ctx: [streaming_services, genre_preferences, persona]"
        )
        self.assertEqual(
            out["ctx"],
            ["streaming_services", "genre_preferences", "persona"],
        )

    def test_empty_inline_list(self):
        from app.skills.loader_helpers import _parse_simple_yaml
        out = _parse_simple_yaml("ctx: []")
        self.assertEqual(out["ctx"], [])

    def test_inline_list_with_quoted_items(self):
        from app.skills.loader_helpers import _parse_simple_yaml
        out = _parse_simple_yaml('ctx: ["a b", "c d"]')
        self.assertEqual(out["ctx"], ["a b", "c d"])


class ValidContextTypesTests(unittest.TestCase):
    def test_v44_new_context_types(self):
        from app.skills.loader_helpers import VALID_REQUIRES_USER_CONTEXT
        # v4.4.0 added these
        self.assertIn("streaming_services", VALID_REQUIRES_USER_CONTEXT)
        self.assertIn("genre_preferences", VALID_REQUIRES_USER_CONTEXT)
        self.assertIn("rideshare_preference", VALID_REQUIRES_USER_CONTEXT)
        self.assertIn("home_location", VALID_REQUIRES_USER_CONTEXT)

    def test_v42_context_types_still_valid(self):
        from app.skills.loader_helpers import VALID_REQUIRES_USER_CONTEXT
        # v4.2.0 originals
        self.assertIn("body_schema", VALID_REQUIRES_USER_CONTEXT)
        self.assertIn("persona", VALID_REQUIRES_USER_CONTEXT)
        self.assertIn("memories", VALID_REQUIRES_USER_CONTEXT)
        self.assertIn("events", VALID_REQUIRES_USER_CONTEXT)
        self.assertIn("goals", VALID_REQUIRES_USER_CONTEXT)


class MigrationTests(unittest.TestCase):
    def test_v44_migration_adds_right_columns(self):
        from pathlib import Path
        migration = (
            Path(backend_dir)
            / "migrations"
            / "versions"
            / "20260915_0004_movie_skill.py"
        )
        text = migration.read_text()
        # The migration should add these 4 columns
        for col in (
            "streaming_services",
            "genre_preferences",
            "mature_content",
            "rideshare_preference",
        ):
            self.assertIn(col, text, f"migration missing {col}")

    def test_v44_migration_purely_additive(self):
        from pathlib import Path
        migration = (
            Path(backend_dir)
            / "migrations"
            / "versions"
            / "20260915_0004_movie_skill.py"
        )
        text = migration.read_text()
        # No UPDATE/DELETE statements in upgrade
        upgrade_section = text.split("def upgrade()")[1].split("def downgrade()")[0]
        self.assertNotIn("DELETE", upgrade_section.upper())
        self.assertNotIn("UPDATE", upgrade_section.upper())
        self.assertNotIn("TRUNCATE", upgrade_section.upper())


if __name__ == "__main__":
    unittest.main()
