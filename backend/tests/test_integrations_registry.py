"""v4.7.0 tests for the integration registry.

The integrations.py module defines the closed set of services
the butler can connect to. The 5 first integrations are
Spotify, Strava, Notion, Todoist, Pocket.

Hard rule coverage:
- 5 integrations defined
- service_ids are unique
- All service_ids are valid (snake_case, 3-40 chars)
- All base_urls start with https://
- All sensitive_domains are "third-party-data"
- All max_calls_per_invocation are in [1, 10]
- get_integration + is_valid_service_id + list_service_ids
  all work as expected
- validate_integration_spec catches the right things
"""
import importlib.util
import re
import sys
import unittest
from pathlib import Path


backend_dir = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Load the integrations module
integrations_mod = _load(
    "compliance.integrations",
    backend_dir / "compliance" / "integrations.py",
)


# Convenience aliases
INTEGRATION_REGISTRY = integrations_mod.INTEGRATION_REGISTRY
get_integration = integrations_mod.get_integration
is_valid_service_id = integrations_mod.is_valid_service_id
list_service_ids = integrations_mod.list_service_ids
validate_integration_spec = integrations_mod.validate_integration_spec
IntegrationSpec = integrations_mod.IntegrationSpec
SPOTIFY = integrations_mod.SPOTIFY
STRAVA = integrations_mod.STRAVA
NOTION = integrations_mod.NOTION
TODOIST = integrations_mod.TODOIST
POCKET = integrations_mod.POCKET


# ---------------------------------------------------------------------------
# Registry size + uniqueness
# ---------------------------------------------------------------------------

class RegistryShapeTests(unittest.TestCase):
    def test_5_integrations_defined(self):
        # Spotify, Strava, Notion, Todoist, Pocket
        self.assertEqual(len(INTEGRATION_REGISTRY), 5)

    def test_service_ids_unique(self):
        ids = [s.service_id for s in INTEGRATION_REGISTRY]
        self.assertEqual(len(set(ids)), len(ids))

    def test_all_v47_service_ids_present(self):
        ids = set(list_service_ids())
        self.assertEqual(
            ids,
            {"spotify", "strava", "notion", "todoist", "pocket"},
        )


class IntegrationSpecValidationTests(unittest.TestCase):
    """Every spec in the registry must pass validate_integration_spec."""

    def test_all_specific_specs_valid(self):
        for spec in INTEGRATION_REGISTRY:
            err = validate_integration_spec(spec)
            self.assertIsNone(
                err,
                f"{spec.service_id!r} fails validation: {err}"
            )


# ---------------------------------------------------------------------------
# Per-spec invariants
# ---------------------------------------------------------------------------

class SpecInvariantsTests(unittest.TestCase):
    def _check(self, spec: IntegrationSpec) -> None:
        self.assertTrue(
            spec.service_id.replace("_", "").isalnum(),
            f"{spec.service_id!r} must be alphanumeric (snake_case)"
        )
        self.assertGreaterEqual(len(spec.service_id), 3)
        self.assertLessEqual(len(spec.service_id), 40)
        self.assertTrue(
            spec.base_url.startswith("https://"),
            f"{spec.service_id!r} base_url must be https"
        )
        self.assertEqual(spec.sensitive_domain, "third-party-data")
        self.assertGreaterEqual(spec.max_calls_per_invocation, 1)
        self.assertLessEqual(spec.max_calls_per_invocation, 10)
        self.assertTrue(spec.key_format_hint.strip())
        self.assertTrue(spec.scope_description.strip())

    def test_spotify(self):
        self._check(SPOTIFY)

    def test_strava(self):
        self._check(STRAVA)

    def test_notion(self):
        self._check(NOTION)

    def test_todoist(self):
        self._check(TODOIST)

    def test_pocket(self):
        self._check(POCKET)


# ---------------------------------------------------------------------------
# Display name vs service_id
# ---------------------------------------------------------------------------

class DisplayNameTests(unittest.TestCase):
    """The display_name is what the user sees in the UI. The
    service_id is the machine name. They should be different —
    display_name is the human-friendly brand, service_id is
    the snake_case technical name."""

    def test_display_names_have_no_underscores(self):
        for spec in INTEGRATION_REGISTRY:
            self.assertNotIn(
                "_", spec.display_name,
                f"{spec.service_id!r} display_name has underscores"
            )

    def test_display_names_title_case(self):
        # Spotify, Strava, Notion, Todoist, Pocket
        for spec in INTEGRATION_REGISTRY:
            self.assertEqual(
                spec.display_name, spec.display_name.title(),
                f"{spec.service_id!r} display_name not title case"
            )

    def test_display_names_not_empty(self):
        for spec in INTEGRATION_REGISTRY:
            self.assertGreater(len(spec.display_name), 0)


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------

class LookupTests(unittest.TestCase):
    def test_get_integration_known(self):
        s = get_integration("spotify")
        self.assertIsNotNone(s)
        self.assertEqual(s.service_id, "spotify")
        self.assertEqual(s.display_name, "Spotify")

    def test_get_integration_unknown(self):
        self.assertIsNone(get_integration("not-a-service"))
        self.assertIsNone(get_integration(""))

    def test_is_valid_service_id_known(self):
        self.assertTrue(is_valid_service_id("spotify"))
        self.assertTrue(is_valid_service_id("pocket"))

    def test_is_valid_service_id_unknown(self):
        self.assertFalse(is_valid_service_id("not-a-service"))
        self.assertFalse(is_valid_service_id(""))
        self.assertFalse(is_valid_service_id("SPOTIFY"))  # case sensitive

    def test_list_service_ids_returns_all(self):
        ids = list_service_ids()
        self.assertEqual(len(ids), 5)
        for s in ("spotify", "strava", "notion", "todoist", "pocket"):
            self.assertIn(s, ids)


# ---------------------------------------------------------------------------
# validate_integration_spec
# ---------------------------------------------------------------------------

class ValidateIntegrationSpecTests(unittest.TestCase):
    def test_valid_spec_passes(self):
        spec = IntegrationSpec(
            service_id="newservice",
            display_name="New Service",
            key_format_hint="a token",
            scope_description="read your stuff",
            base_url="https://api.newservice.com",
            max_calls_per_invocation=3,
        )
        self.assertIsNone(validate_integration_spec(spec))

    def test_invalid_service_id_uppercase_rejected(self):
        spec = IntegrationSpec(
            service_id="NewService",
            display_name="New Service",
            key_format_hint="x",
            scope_description="y",
            base_url="https://api.example.com",
        )
        self.assertIsNotNone(validate_integration_spec(spec))

    def test_too_short_service_id_rejected(self):
        spec = IntegrationSpec(
            service_id="ab",
            display_name="x",
            key_format_hint="x",
            scope_description="x",
            base_url="https://api.example.com",
        )
        self.assertIsNotNone(validate_integration_spec(spec))

    def test_too_long_service_id_rejected(self):
        spec = IntegrationSpec(
            service_id="a" * 41,
            display_name="x",
            key_format_hint="x",
            scope_description="x",
            base_url="https://api.example.com",
        )
        self.assertIsNotNone(validate_integration_spec(spec))

    def test_http_base_url_rejected(self):
        spec = IntegrationSpec(
            service_id="valid_id",
            display_name="x",
            key_format_hint="x",
            scope_description="x",
            base_url="http://api.example.com",  # not https
        )
        self.assertIsNotNone(validate_integration_spec(spec))

    def test_empty_key_format_hint_rejected(self):
        spec = IntegrationSpec(
            service_id="valid_id",
            display_name="x",
            key_format_hint="   ",  # whitespace only
            scope_description="x",
            base_url="https://api.example.com",
        )
        self.assertIsNotNone(validate_integration_spec(spec))

    def test_empty_scope_description_rejected(self):
        spec = IntegrationSpec(
            service_id="valid_id",
            display_name="x",
            key_format_hint="x",
            scope_description="",
            base_url="https://api.example.com",
        )
        self.assertIsNotNone(validate_integration_spec(spec))

    def test_wrong_sensitive_domain_rejected(self):
        spec = IntegrationSpec(
            service_id="valid_id",
            display_name="x",
            key_format_hint="x",
            scope_description="x",
            base_url="https://api.example.com",
            sensitive_domain="other",
        )
        self.assertIsNotNone(validate_integration_spec(spec))

    def test_max_calls_too_low_rejected(self):
        spec = IntegrationSpec(
            service_id="valid_id",
            display_name="x",
            key_format_hint="x",
            scope_description="x",
            base_url="https://api.example.com",
            max_calls_per_invocation=0,
        )
        self.assertIsNotNone(validate_integration_spec(spec))

    def test_max_calls_too_high_rejected(self):
        spec = IntegrationSpec(
            service_id="valid_id",
            display_name="x",
            key_format_hint="x",
            scope_description="x",
            base_url="https://api.example.com",
            max_calls_per_invocation=11,
        )
        self.assertIsNotNone(validate_integration_spec(spec))


if __name__ == "__main__":
    unittest.main()
