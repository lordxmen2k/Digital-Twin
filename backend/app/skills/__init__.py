"""Skills package (v4.1.0).

Each skill is a subdirectory containing a SKILL.md file. The skill_loader
walks this directory at startup, parses every SKILL.md, validates the
schema, and registers valid skills in the in-memory SKILL_REGISTRY.

In v4.1.0, this directory is intentionally EMPTY — no skills ship yet.
The first skill (fridge-recipe) is added in v4.3.0. The empty package
plus the loader prove the architecture without shipping any behavior.

Skill file format (SKILL.md):

    ---
    name: <id>           # required, 1-100 chars, matches directory name
    version: <semver>    # required, e.g. "0.1.0"
    description: <text>  # required, 20-500 chars (orchestrator matching)
    category: <str>      # required, e.g. "cooking"
    sensitive_domain: <one-of-None|money|legal|medical|investment>
    requires_user_context: [list, of, fields]
    cost_estimate:
      min_usd: 0.01
      typical_usd: 0.04
      max_usd: 0.15
    default_voice_neutral: true|false
    ---

    # <Title>

    <Markdown body, >= 200 chars>

    ## Tone
    [required section, at least one paragraph]

    ## Clarify First
    [required section, max 3 questions, borghei pattern]
    - [ ] question 1
    - [ ] question 2
    - [ ] question 3 (max)

    ## Workflows
    [optional, describes the skill's steps]
"""
__all__ = ["loader", "loader_helpers"]
