"""Unit tests for the skill loader (v4.1.0).

12 tests covering the 8 hard validation rules + 4 lifecycle tests.

Uses the same importlib + sys.modules pattern as the other test
runners in this project (sandbox lacks pytest).
"""
from __future__ import annotations

import importlib.util
import sys
import textwrap
import tempfile
import unittest
from pathlib import Path


backend_dir = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "app.skills.loader_helpers",
    backend_dir / "app" / "skills" / "loader_helpers.py",
)
mod = importlib.util.module_from_spec(spec)
sys.modules["app.skills.loader_helpers"] = mod
spec.loader.exec_module(mod)
loader_helpers = mod


# ---------------------------------------------------------------------------
# Test fixtures: minimal valid SKILL.md
# ---------------------------------------------------------------------------

VALID_SKILL_MD = textwrap.dedent("""\
    ---
    name: test-skill
    version: 0.1.0
    description: A test skill for unit testing the loader. Nothing fancy.
    category: testing
    cost_estimate:
      max_usd: 0.05
    ---

    # Test Skill

    This is a test skill body. It exists only to verify the
    loader validates SKILL.md files correctly. The body must be
    at least 200 characters long, which this one is by virtue of
    being a paragraph of text that goes on for a while.

    ## Tone
    This is the required Tone section. The test skill is direct
    and helpful, but not performative.

    ## Clarify First
    - [ ] What is the test's expected output?
    - [ ] Should the test be deterministic?
""")


def _write_skill(tmpdir: Path, name: str, body: str = VALID_SKILL_MD) -> Path:
    """Write a SKILL.md to a temp directory, return the dir."""
    skill_dir = tmpdir / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(body, encoding="utf-8")
    return skill_dir


# ---------------------------------------------------------------------------
# Constraint tests
# ---------------------------------------------------------------------------

def test_valid_skill_loads():
    """Happy path: a valid SKILL.md parses cleanly."""
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _write_skill(Path(tmp), "test-skill")
        spec = loader_helpers.parse_skill_md(skill_dir / "SKILL.md")
        assert spec.id == "test-skill"
        assert spec.version == "0.1.0"
        assert spec.category == "testing"
        assert spec.sensitive_domain is None
        assert spec.cost_max() == 0.05


def test_missing_yaml_frontmatter_rejected():
    body = VALID_SKILL_MD.replace("---\nname: test-skill", "name: test-skill")
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _write_skill(Path(tmp), "test-skill", body)
        try:
            loader_helpers.parse_skill_md(skill_dir / "SKILL.md")
        except loader_helpers.SkillValidationError as e:
            assert "frontmatter" in str(e).lower() or "---" in str(e)
            return
        raise AssertionError("Expected SkillValidationError")


def test_missing_name_rejected():
    body = VALID_SKILL_MD.replace("name: test-skill", "version: 0.1.0")
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _write_skill(Path(tmp), "test-skill", body)
        try:
            loader_helpers.parse_skill_md(skill_dir / "SKILL.md")
        except loader_helpers.SkillValidationError as e:
            assert "name" in str(e).lower()
            return
        raise AssertionError("Expected SkillValidationError")


def test_description_too_short_rejected():
    body = VALID_SKILL_MD.replace(
        "description: A test skill for unit testing the loader. Nothing fancy.",
        "description: too short"
    )
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _write_skill(Path(tmp), "test-skill", body)
        try:
            loader_helpers.parse_skill_md(skill_dir / "SKILL.md")
        except loader_helpers.SkillValidationError as e:
            assert "description" in str(e).lower()
            return
        raise AssertionError("Expected SkillValidationError")


def test_description_too_long_rejected():
    long_desc = "x" * 600
    body = VALID_SKILL_MD.replace(
        "description: A test skill for unit testing the loader. Nothing fancy.",
        f"description: {long_desc}"
    )
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _write_skill(Path(tmp), "test-skill", body)
        try:
            loader_helpers.parse_skill_md(skill_dir / "SKILL.md")
        except loader_helpers.SkillValidationError as e:
            assert "description" in str(e).lower()
            return
        raise AssertionError("Expected SkillValidationError")


def test_body_too_short_rejected():
    body = textwrap.dedent("""\
        ---
        name: short-skill
        version: 0.1.0
        description: A test skill with a too-short body. Should be rejected.
        category: testing
        cost_estimate:
          max_usd: 0.05
        ---

        # Short

        ## Tone
        Short.

        ## Clarify First
        - [ ] question?
    """)
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _write_skill(Path(tmp), "short-skill", body)
        try:
            loader_helpers.parse_skill_md(skill_dir / "SKILL.md")
        except loader_helpers.SkillValidationError as e:
            assert "body" in str(e).lower() or "200" in str(e)
            return
        raise AssertionError("Expected SkillValidationError")


def test_missing_tone_section_rejected():
    body = VALID_SKILL_MD.replace("## Tone\nThis is the required", "## NotTone\nNot the required")
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _write_skill(Path(tmp), "test-skill", body)
        try:
            loader_helpers.parse_skill_md(skill_dir / "SKILL.md")
        except loader_helpers.SkillValidationError as e:
            assert "tone" in str(e).lower()
            return
        raise AssertionError("Expected SkillValidationError")


def test_missing_clarify_first_rejected():
    body = VALID_SKILL_MD.replace("## Clarify First", "## Other Section")
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _write_skill(Path(tmp), "test-skill", body)
        try:
            loader_helpers.parse_skill_md(skill_dir / "SKILL.md")
        except loader_helpers.SkillValidationError as e:
            assert "clarify" in str(e).lower()
            return
        raise AssertionError("Expected SkillValidationError")


def test_invalid_sensitive_domain_rejected():
    body = VALID_SKILL_MD.replace("category: testing", "category: testing\nsensitive_domain: crypto")
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _write_skill(Path(tmp), "test-skill", body)
        try:
            loader_helpers.parse_skill_md(skill_dir / "SKILL.md")
        except loader_helpers.SkillValidationError as e:
            assert "sensitive_domain" in str(e).lower()
            return
        raise AssertionError("Expected SkillValidationError")


def test_valid_sensitive_domain_accepted():
    for d in ("money", "legal", "medical", "investment"):
        body = VALID_SKILL_MD.replace("category: testing", f"category: testing\nsensitive_domain: {d}")
        with tempfile.TemporaryDirectory() as tmp:
            skill_dir = _write_skill(Path(tmp), "test-skill", body)
            spec = loader_helpers.parse_skill_md(skill_dir / "SKILL.md")
            assert spec.sensitive_domain == d, f"failed for domain={d}"


def test_cost_estimate_bounds_enforced():
    body = VALID_SKILL_MD.replace("max_usd: 0.05", "max_usd: 100.0")
    with tempfile.TemporaryDirectory() as tmp:
        skill_dir = _write_skill(Path(tmp), "test-skill", body)
        try:
            loader_helpers.parse_skill_md(skill_dir / "SKILL.md")
        except loader_helpers.SkillValidationError as e:
            assert "max_usd" in str(e).lower() or "cost" in str(e).lower()
            return
        raise AssertionError("Expected SkillValidationError")


def test_loader_refuses_to_start_with_invalid_skill():
    """The loader.load_all() must raise on any invalid skill in the
    directory. No silent skip."""
    # Reload the loader module fresh to ensure SKILL_REGISTRY is clean
    loader_spec = importlib.util.spec_from_file_location(
        "app.services.skill_loader_test",
        backend_dir / "app" / "services" / "skill_loader.py",
    )
    loader_mod = importlib.util.module_from_spec(loader_spec)
    sys.modules["app.services.skill_loader_test"] = loader_mod
    loader_spec.loader.exec_module(loader_mod)

    with tempfile.TemporaryDirectory() as tmp:
        # Write one valid skill + one invalid skill (missing body)
        _write_skill(Path(tmp), "valid-skill")
        _write_skill(
            Path(tmp), "invalid-skill",
            "---\nname: invalid-skill\nversion: 0.1.0\n"
            "description: This skill is missing its body section entirely.\n"
            "category: testing\ncost_estimate:\n  max_usd: 0.05\n---\n\n# Tiny\n",
        )
        try:
            loader_mod.load_all(Path(tmp))
        except loader_helpers.SkillValidationError as e:
            assert "invalid-skill" in str(e)
            return
        raise AssertionError("Expected SkillValidationError on invalid skill")
