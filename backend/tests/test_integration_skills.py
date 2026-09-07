"""v4.7.0 tests for the 5 integration SKILL.md files.

Verifies:
- All 5 skills load via the SKILL.md loader
- Each has requires_credentials set to the right service
- Each has sensitive_domain = third-party-data
- Each has cost_estimate.max_usd <= 0.10
- Each has the right category
- Each has sensible body content (the LLM instruction text)
- The runner's credentials gate works:
  - When credentials_check returns False: friendly refusal
  - When credentials_check returns True: skill runs normally
  - When credentials_check is None (no check): skill runs
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import textwrap
import uuid
from pathlib import Path

import unittest


backend_dir = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Pre-load the dependency chain
loader_helpers = _load(
    "app.skills.loader_helpers",
    backend_dir / "app" / "skills" / "loader_helpers.py",
)
loader_mod = _load(
    "app.services.skill_loader",
    backend_dir / "app" / "services" / "skill_loader.py",
)
integrations_mod = _load(
    "compliance.integrations",
    backend_dir / "compliance" / "integrations.py",
)
learned_skill_prompts = _load(
    "app.services.learned_skill_prompts",
    backend_dir / "app" / "services" / "learned_skill_prompts.py",
)
learned_skill = _load(
    "app.services.learned_skill",
    backend_dir / "app" / "services" / "learned_skill.py",
)
runner = _load(
    "app.services.skill_runner",
    backend_dir / "app" / "services" / "skill_runner.py",
)
# Patch the runner to share state with the loader
runner.SKILL_REGISTRY = loader_mod.SKILL_REGISTRY
runner.get = loader_mod.get
runner.is_loaded = loader_mod.is_loaded


# ---------------------------------------------------------------------------
# Skill loading
# ---------------------------------------------------------------------------

V47_INTEGRATION_SKILLS = (
    "spotify-mood",
    "strava-activity",
    "notion-recall",
    "todoist-tasks",
    "pocket-read-later",
)


class IntegrationSkillsLoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Load from the real skills dir
        loader_mod.load_all(backend_dir / "app" / "skills")

    def test_all_5_integration_skills_loaded(self):
        for sid in V47_INTEGRATION_SKILLS:
            rs = loader_mod.get(sid)
            self.assertIsNotNone(rs, f"{sid} not loaded")
            self.assertEqual(rs.spec.id, sid)


class IntegrationSkillSpecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        loader_mod.load_all(backend_dir / "app" / "skills")

    def test_requires_credentials_set(self):
        expected = {
            "spotify-mood": "spotify",
            "strava-activity": "strava",
            "notion-recall": "notion",
            "todoist-tasks": "todoist",
            "pocket-read-later": "pocket",
        }
        for sid, expected_service in expected.items():
            rs = loader_mod.get(sid)
            self.assertEqual(
                rs.spec.requires_credentials, expected_service,
                f"{sid} requires_credentials != {expected_service}"
            )

    def test_sensitive_domain_third_party(self):
        for sid in V47_INTEGRATION_SKILLS:
            rs = loader_mod.get(sid)
            self.assertEqual(
                rs.spec.sensitive_domain, "third-party-data",
                f"{sid} sensitive_domain should be third-party-data"
            )

    def test_cost_max_under_10_cents(self):
        # All integration skills are read-only; cost should be
        # small (the LLM just summarizes fetched data)
        for sid in V47_INTEGRATION_SKILLS:
            rs = loader_mod.get(sid)
            self.assertLessEqual(
                rs.spec.cost_max(), 0.10,
                f"{sid} cost_max > $0.10"
            )

    def test_categories_reasonable(self):
        # Each integration skill should land in a sensible category
        # (entertainment, health-lifestyle, productivity)
        for sid in V47_INTEGRATION_SKILLS:
            rs = loader_mod.get(sid)
            self.assertIn(
                rs.spec.category,
                ("entertainment", "health-lifestyle", "productivity"),
                f"{sid} category {rs.spec.category!r} not in expected set"
            )

    def test_no_write_scope_in_any_body(self):
        # None of the integration skills should have body text that
        # suggests writing to the 3rd-party API. Each one must
        # have either "read-only" or "read access" + a list of
        # things the butler cannot do (and that list must include
        # some write-y operation).
        writey_words = ("post", "create", "add", "write", "delete", "edit")
        for sid in V47_INTEGRATION_SKILLS:
            rs = loader_mod.get(sid)
            body_lower = rs.spec.body.lower()
            # Must have either 'read-only' or 'read access'
            self.assertTrue(
                "read-only" in body_lower or "read access" in body_lower,
                f"{sid} body should declare read-only / read access scope"
            )
            # And it should say 'cannot' (listing what the butler cannot do)
            self.assertIn(
                "cannot", body_lower,
                f"{sid} body should list what it cannot do"
            )
            # And at least one of the write-y words must appear in
            # the cannot list
            cannot_section = body_lower.split("cannot")[1] if "cannot" in body_lower else ""
            self.assertTrue(
                any(w in cannot_section for w in writey_words),
                f"{sid} cannot-section should include a write-y word"
            )


# ---------------------------------------------------------------------------
# Skill runner credentials gate
# ---------------------------------------------------------------------------

class RunnerCredentialsGateTests(unittest.TestCase):
    """The runner must refuse to invoke a credentialed skill
    if the user has no active credential for that service.
    The refusal must be friendly, not technical."""

    def _make_skill(self, name: str, requires_credentials: str | None = None) -> Path:
        """Write a test skill with optional requires_credentials."""
        tmp = Path(tempfile.mkdtemp())
        skill_dir = tmp / name
        skill_dir.mkdir()
        rc_line = f"requires_credentials: {requires_credentials}\n" if requires_credentials else ""
        body = textwrap.dedent("""\
            # Test skill

            Body for the test skill. The body must be at least 200
            characters long, which this is by virtue of being a
            paragraph of text that goes on for a while. We add some
            extra words here just to be safe. The body has to be
            substantive.

            ## Tone
            Helpful, not performative.

            ## Clarify First
            - [ ] Any setup question?
        """)
        # Build the frontmatter piece by piece
        fm_lines = [
            "---",
            f"name: {name}",
            "version: 0.1.0",
            "description: A test skill. Long enough to pass validation.",
            "category: testing",
            "cost_estimate:",
            "  max_usd: 0.05",
        ]
        if requires_credentials:
            fm_lines.append(f"requires_credentials: {requires_credentials}")
        fm_lines.append("---")
        md = "\n".join(fm_lines) + "\n"
        (skill_dir / "SKILL.md").write_text(md + body, encoding="utf-8")
        return tmp

    def setUp(self):
        loader_mod.SKILL_REGISTRY.clear()
        runner.SKILL_REGISTRY.clear()

    def test_credentialed_skill_refused_when_no_credential(self):
        skills_dir = self._make_skill("test-cred-skill", requires_credentials="spotify")
        loader_mod.load_all(skills_dir)
        r = runner.run(
            skill_id="test-cred-skill",
            user_message="what should I listen to?",
            user_id=uuid.uuid4(),
            credentials_check=lambda uid, svc: False,  # no credential
        )
        self.assertTrue(r.refused)
        self.assertEqual(r.refusal_id, "credentials-not-connected")
        self.assertIn("Spotify", r.text)
        self.assertIn("/settings/credentials", r.text)
        # No LLM call was made
        self.assertNotIn("prompt", dir(r))  # sanity

    def test_credentialed_skill_runs_when_credential_present(self):
        skills_dir = self._make_skill("test-cred-skill", requires_credentials="spotify")
        loader_mod.load_all(skills_dir)
        captured = {}
        def llm(prompt):
            captured["prompt"] = prompt
            return "stub", 0.0
        r = runner.run(
            skill_id="test-cred-skill",
            user_message="what should I listen to?",
            user_id=uuid.uuid4(),
            llm_call=llm,
            credentials_check=lambda uid, svc: True,  # has credential
        )
        self.assertFalse(r.refused, f"unexpected refusal: {r.error}")
        self.assertEqual(r.text, "stub")
        # The skill was actually invoked
        self.assertIn("prompt", captured)

    def test_credentialed_skill_runs_when_no_check_provided(self):
        """For backward compat: callers that don't pass
        credentials_check get the old behavior (no check)."""
        skills_dir = self._make_skill("test-cred-skill", requires_credentials="spotify")
        loader_mod.load_all(skills_dir)
        r = runner.run(
            skill_id="test-cred-skill",
            user_message="what should I listen to?",
            user_id=uuid.uuid4(),
            llm_call=lambda p: ("stub", 0.0),
            # No credentials_check -> default None -> skip the gate
        )
        self.assertFalse(r.refused, f"unexpected refusal: {r.error}")

    def test_non_credentialed_skill_ignores_credentials_check(self):
        """A skill without requires_credentials must NEVER hit
        the credentials gate, even if credentials_check is
        provided."""
        skills_dir = self._make_skill("test-no-cred-skill")  # no requires_credentials
        loader_mod.load_all(skills_dir)
        r = runner.run(
            skill_id="test-no-cred-skill",
            user_message="hello",
            user_id=uuid.uuid4(),
            llm_call=lambda p: ("stub", 0.0),
            credentials_check=lambda uid, svc: False,  # even with no creds, should not refuse
        )
        self.assertFalse(r.refused, f"unexpected refusal: {r.error}")


# ---------------------------------------------------------------------------
# Unknown service_id is rejected by the SKILL.md loader
# ---------------------------------------------------------------------------

class SkillValidationTests(unittest.TestCase):
    def test_unknown_service_id_in_skill_rejected(self):
        tmp = Path(tempfile.mkdtemp())
        skill_dir = tmp / "bad-skill"
        skill_dir.mkdir()
        body = textwrap.dedent("""\
            # Bad skill

            Body for the test skill. The body must be at least 200
            characters long, which this is by virtue of being a
            paragraph of text that goes on for a while. We add some
            extra words here just to be safe.
        """)
        md = textwrap.dedent("""\
            ---
            name: bad-skill
            version: 0.1.0
            description: A bad skill with an unknown service id. Long enough.
            category: testing
            cost_estimate:
              max_usd: 0.05
            requires_credentials: not-a-real-service
            ---
        """)
        (skill_dir / "SKILL.md").write_text(md + body, encoding="utf-8")
        from app.skills.loader_helpers import SkillValidationError
        with self.assertRaises(SkillValidationError) as cm:
            loader_mod.load_all(tmp)
        self.assertIn("not-a-real-service", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
