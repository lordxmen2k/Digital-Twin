"""Helpers for parsing + validating SKILL.md (v4.1.0).

A SKILL.md is a YAML frontmatter block (between two `---` lines) followed
by a Markdown body. The body MUST contain `## Tone` and `## Clarify First`
sections (validated here).

This module is pure (no I/O beyond the file read). It does NOT import
the rest of the project so it can be unit-tested in isolation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final


# ---------------------------------------------------------------------------
# Closed sets (also defined in compliance/sensitive_domains.py; this is
# the source of truth for the loader-side validation).
# ---------------------------------------------------------------------------

VALID_SENSITIVE_DOMAINS: Final[frozenset[str | None]] = frozenset({
    None, "money", "legal", "medical", "investment",
    # v4.7.0: integration skills (Spotify, Strava, Notion, Todoist,
    # Pocket) tag themselves with 'third-party-data' so the audit
    # log knows the output is derived from a 3rd-party API the user
    # authorized. The tag does NOT change the disclaimer flow (no
    # disclaimer is needed for "the butler read your Spotify"), but
    # it does change the audit trail.
    "third-party-data",
})

# Context that a skill can require from the user. The dispatcher checks
# these are present before invoking; if missing, the runner triggers
# the skill's Clarify First prompts.
VALID_REQUIRES_USER_CONTEXT: Final[frozenset[str]] = frozenset({
    "body_schema", "persona", "memories", "events", "goals",
    # v4.4.0 additions
    "streaming_services",   # for movie-recommendation
    "genre_preferences",    # for movie-recommendation
    "rideshare_preference", # for out_with_friends scenario
    "home_location",        # for any location-aware flow
})

# Cost estimate bounds. max_usd < 0.001 is meaningless; > 10.00 is too
# high for a single chat turn (per the v4.1.0 design note).
COST_MIN_USD_LOWER: Final[float] = 0.001
COST_MAX_USD_UPPER: Final[float] = 10.00

# Description bounds (used by the dispatcher for matching).
DESCRIPTION_MIN_CHARS: Final[int] = 20
DESCRIPTION_MAX_CHARS: Final[int] = 500

# Markdown body minimum (prevents stub skills from shipping).
BODY_MIN_CHARS: Final[int] = 200


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class SkillValidationError(ValueError):
    """Raised when a SKILL.md fails validation. The error message is
    human-readable (used in startup logs and in the test harness)."""
    pass


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SkillSpec:
    """The parsed + validated spec for one skill.

    Loaded from disk once at startup. Persisted to the `skills` DB table.
    Used by the dispatcher for matching and by the runner for execution.
    """
    id: str
    version: str
    name: str
    description: str
    category: str
    sensitive_domain: str | None
    requires_user_context: tuple[str, ...]
    cost_estimate: dict[str, float]
    default_voice_neutral: bool
    body: str
    md_path: str
    # v4.7.0: optional credentials requirement. If set, the skill
    # needs the user to have a stored token for this service before
    # it can run. The runner checks via CredentialsVault and
    # returns the friendly 'paste your X key' refusal if not
    # connected. The value must be in VALID_REQUIRES_CREDENTIALS
    # (the closed set in compliance/integrations.py).
    requires_credentials: str | None = None

    def cost_max(self) -> float:
        return float(self.cost_estimate.get("max_usd", 0.0))

    def cost_typical(self) -> float:
        return float(self.cost_estimate.get("typical_usd", 0.0))

    def matches_user_context(self, user_has: frozenset[str]) -> bool:
        """Return True iff the skill's requires_user_context is a
        subset of what the user currently has configured."""
        return set(self.requires_user_context).issubset(user_has)


# ---------------------------------------------------------------------------
# YAML frontmatter parsing (no PyYAML dependency — v4.1.0 keeps deps minimal)
# ---------------------------------------------------------------------------

_FRONTMATTER_RE = re.compile(
    r"\A---[ \t]*\n(.*?)\n---[ \t]*\n(.*)\Z",
    re.DOTALL,
)


def _parse_simple_yaml(text: str) -> dict:
    """Parse a tiny subset of YAML: top-level scalars, lists, and 1-level
    nested mappings. Enough for the SKILL.md frontmatter.

    Why not PyYAML: the frontmatter is small, the structure is fixed,
    and avoiding the dep keeps v4.1.0's surface small. If a skill ever
    needs richer YAML, swap to PyYAML behind this function.
    """
    out: dict = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()
        if not line or line.lstrip().startswith("#"):
            i += 1
            continue
        # Top-level key
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*?)\s*$", line)
        if not m:
            i += 1
            continue
        key, value = m.group(1), m.group(2)
        if value == "":
            # Could be a list or a nested mapping; look ahead
            j = i + 1
            while j < len(lines) and (lines[j].strip() == "" or lines[j].lstrip().startswith("#")):
                j += 1
            if j < len(lines) and lines[j].startswith("  - "):
                # List
                lst: list = []
                k = j
                while k < len(lines) and lines[k].startswith("  - "):
                    item = lines[k][4:].strip()
                    # Strip surrounding quotes if any
                    if (item.startswith('"') and item.endswith('"')) or \
                       (item.startswith("'") and item.endswith("'")):
                        item = item[1:-1]
                    lst.append(item)
                    k += 1
                out[key] = lst
                i = k
                continue
            if j < len(lines) and re.match(r"^  [A-Za-z_]", lines[j]):
                # Nested mapping
                nested: dict = {}
                k = j
                while k < len(lines) and lines[k].startswith("  "):
                    nm = re.match(r"^  ([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*?)\s*$", lines[k])
                    if not nm:
                        break
                    nk, nv = nm.group(1), nm.group(2)
                    try:
                        nested[nk] = float(nv)
                    except ValueError:
                        if (nv.startswith('"') and nv.endswith('"')) or \
                           (nv.startswith("'") and nv.endswith("'")):
                            nv = nv[1:-1]
                        nested[nk] = nv
                    k += 1
                out[key] = nested
                i = k
                continue
            # Empty value
            out[key] = ""
            i += 1
            continue
        # Scalar
        if (value.startswith('"') and value.endswith('"')) or \
           (value.startswith("'") and value.endswith("'")):
            value = value[1:-1]
        # Strip block-scalar marker
        if value in {"|", ">", "|-", ">-"}:
            # Collect indented lines
            buf: list[str] = []
            j = i + 1
            while j < len(lines) and (lines[j].startswith("  ") or lines[j].strip() == ""):
                buf.append(lines[j].lstrip())
                j += 1
            out[key] = "\n".join(buf).strip()
            i = j
            continue
        # Try numeric / bool
        if value.lower() == "true":
            out[key] = True
        elif value.lower() == "false":
            out[key] = False
        elif value == "null" or value == "~":
            out[key] = None
        else:
            # v4.4.0: inline flow-style list, e.g. [a, b, "c d"]
            if value.startswith("[") and value.endswith("]"):
                inner = value[1:-1].strip()
                if inner == "":
                    out[key] = []
                else:
                    items = _split_flow_list(inner)
                    out[key] = items
                i += 1
                continue
            try:
                out[key] = float(value) if "." in value else int(value)
            except ValueError:
                out[key] = value
        i += 1
    return out


def _split_flow_list(inner: str) -> list:
    """Split a flow-style YAML list body like 'a, b, "c d"' into ['a', 'b', 'c d'].

    Handles quoted strings (single or double) and unquoted bare words.
    Commas inside quoted strings are preserved.
    """
    items: list = []
    cur = []
    in_quote: str | None = None  # '"' or "'" or None
    i = 0
    while i < len(inner):
        ch = inner[i]
        if in_quote:
            if ch == in_quote:
                # Closing quote
                in_quote = None
            else:
                cur.append(ch)
            i += 1
            continue
        if ch in ('"', "'"):
            in_quote = ch
            i += 1
            continue
        if ch == ",":
            items.append("".join(cur).strip())
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    if cur:
        items.append("".join(cur).strip())
    return [it for it in items if it]


def _split_frontmatter_and_body(text: str) -> tuple[str, str]:
    """Split a SKILL.md into (raw_frontmatter_yaml, body_markdown)."""
    m = _FRONTMATTER_RE.match(text)
    if not m:
        raise SkillValidationError(
            "SKILL.md must start with a YAML frontmatter block between two "
            "'---' lines, followed by a Markdown body. Got: "
            f"{text[:80]!r}..."
        )
    return m.group(1), m.group(2)


# ---------------------------------------------------------------------------
# Required sections in the body
# ---------------------------------------------------------------------------

def _check_required_sections(body: str) -> None:
    """Enforce the ## Tone and ## Clarify First sections."""
    headings = set()
    for m in re.finditer(r"^##\s+(.+?)\s*$", body, re.MULTILINE):
        headings.add(m.group(1).strip().lower())
    missing = [s for s in ("Tone", "Clarify First") if s.lower() not in headings]
    if missing:
        raise SkillValidationError(
            f"SKILL.md body is missing required section(s): {missing}. "
            "Every skill must have a '## Tone' section and a '## Clarify "
            "First' section. See docs/DESIGN_V4_1_SKILLS_FOUNDATION.md §3.1."
        )


# ---------------------------------------------------------------------------
# The main parse function
# ---------------------------------------------------------------------------

def parse_skill_md(md_path: str | Path) -> SkillSpec:
    """Parse a single SKILL.md file. Raises SkillValidationError on
    any violation. Pure function: only reads the file.

    The returned SkillSpec is ready to be inserted into the `skills`
    table and registered in the in-memory SKILL_REGISTRY.
    """
    p = Path(md_path)
    if not p.exists():
        raise SkillValidationError(f"File not found: {p}")
    if not p.is_file():
        raise SkillValidationError(f"Not a file: {p}")
    if p.suffix.lower() not in {".md", ".markdown"}:
        raise SkillValidationError(
            f"SKILL.md must have a .md extension, got: {p.suffix}"
        )

    text = p.read_text(encoding="utf-8")
    raw_yaml, body = _split_frontmatter_and_body(text)

    try:
        meta = _parse_simple_yaml(raw_yaml)
    except Exception as e:
        raise SkillValidationError(f"Failed to parse YAML frontmatter: {e}") from e

    # --- Required scalar fields ---
    name = meta.get("name")
    if not isinstance(name, str) or not name.strip():
        raise SkillValidationError(
            "YAML frontmatter is missing required field 'name' (string)."
        )
    skill_id = name.strip()
    if not re.match(r"^[a-z0-9][a-z0-9-]{0,99}$", skill_id):
        raise SkillValidationError(
            f"Skill id {skill_id!r} must be lowercase alphanumeric + hyphens, "
            "starting with a letter or digit, max 100 chars."
        )

    # Directory name must match id (defends against renamed dirs)
    expected_dir = p.parent.name
    if expected_dir != skill_id:
        raise SkillValidationError(
            f"Skill id {skill_id!r} does not match its directory name "
            f"{expected_dir!r}. The directory must be named exactly the "
            "same as the skill's `name` field."
        )

    version = meta.get("version")
    if not isinstance(version, str) or not re.match(
        r"^\d+\.\d+\.\d+([-+].*)?$", version
    ):
        raise SkillValidationError(
            f"Skill {skill_id!r} has invalid version {version!r}. "
            "Must be semver, e.g. '0.1.0' or '1.0.0-rc.1'."
        )

    display_name = meta.get("name")  # We use the id as the canonical name
    # If a separate human display name is given, prefer it.
    if "display_name" in meta and isinstance(meta["display_name"], str):
        display_name = str(meta["display_name"]).strip()
    if not display_name:
        raise SkillValidationError(
            f"Skill {skill_id!r} is missing the 'name' field (used for display)."
        )

    description = meta.get("description")
    if not isinstance(description, str):
        raise SkillValidationError(
            f"Skill {skill_id!r} is missing required 'description' (string, "
            "20-500 chars). This is what the dispatcher uses for matching."
        )
    description = description.strip()
    if not (DESCRIPTION_MIN_CHARS <= len(description) <= DESCRIPTION_MAX_CHARS):
        raise SkillValidationError(
            f"Skill {skill_id!r} description length {len(description)} is "
            f"outside [{DESCRIPTION_MIN_CHARS}, {DESCRIPTION_MAX_CHARS}]. "
            "Short descriptions can't be matched; long ones blow the "
            "dispatcher context."
        )

    category = meta.get("category")
    if not isinstance(category, str) or not category.strip():
        raise SkillValidationError(
            f"Skill {skill_id!r} is missing required 'category' (string)."
        )
    category = category.strip().lower()

    # --- Optional fields ---
    sensitive_domain = meta.get("sensitive_domain", None)
    if sensitive_domain not in VALID_SENSITIVE_DOMAINS:
        raise SkillValidationError(
            f"Skill {skill_id!r} has invalid sensitive_domain "
            f"{sensitive_domain!r}. Must be one of: None, 'money', 'legal', "
            "'medical', 'investment'. See compliance/sensitive_domains.py."
        )

    raw_ctx = meta.get("requires_user_context", [])
    if not isinstance(raw_ctx, list):
        raise SkillValidationError(
            f"Skill {skill_id!r} has invalid requires_user_context "
            f"(must be a list, got {type(raw_ctx).__name__})."
        )
    ctx_set = set(raw_ctx)
    unknown = ctx_set - VALID_REQUIRES_USER_CONTEXT
    if unknown:
        raise SkillValidationError(
            f"Skill {skill_id!r} requires_user_context has unknown "
            f"value(s) {sorted(unknown)}. Allowed: "
            f"{sorted(VALID_REQUIRES_USER_CONTEXT)}."
        )
    requires_user_context = tuple(sorted(ctx_set))

    # v4.7.0: requires_credentials (optional)
    requires_credentials_raw = meta.get("requires_credentials", None)
    requires_credentials: str | None = None
    if requires_credentials_raw is not None:
        if not isinstance(requires_credentials_raw, str):
            raise SkillValidationError(
                f"Skill {skill_id!r} has invalid requires_credentials "
                f"(must be a string, got {type(requires_credentials_raw).__name__})."
            )
        # Validate against the closed set in compliance/integrations.py
        from compliance.integrations import is_valid_service_id
        if not is_valid_service_id(requires_credentials_raw):
            from compliance.integrations import list_service_ids
            raise SkillValidationError(
                f"Skill {skill_id!r} requires_credentials "
                f"{requires_credentials_raw!r} is not a known service. "
                f"Allowed: {list(list_service_ids())}."
            )
        requires_credentials = requires_credentials_raw

    raw_cost = meta.get("cost_estimate", {})
    if not isinstance(raw_cost, dict):
        raise SkillValidationError(
            f"Skill {skill_id!r} has invalid cost_estimate (must be a mapping)."
        )
    cost_estimate: dict[str, float] = {}
    for k, v in raw_cost.items():
        try:
            cost_estimate[str(k)] = float(v)
        except (TypeError, ValueError):
            raise SkillValidationError(
                f"Skill {skill_id!r} cost_estimate.{k} must be a number, "
                f"got {v!r}."
            )
    if "max_usd" not in cost_estimate:
        raise SkillValidationError(
            f"Skill {skill_id!r} cost_estimate must include 'max_usd'."
        )
    if not (COST_MIN_USD_LOWER <= cost_estimate["max_usd"] <= COST_MAX_USD_UPPER):
        raise SkillValidationError(
            f"Skill {skill_id!r} cost_estimate.max_usd="
            f"{cost_estimate['max_usd']} is outside "
            f"[{COST_MIN_USD_LOWER}, {COST_MAX_USD_UPPER}]."
        )

    default_voice_neutral = bool(meta.get("default_voice_neutral", False))

    # --- Body ---
    body = body.strip()
    if len(body) < BODY_MIN_CHARS:
        raise SkillValidationError(
            f"Skill {skill_id!r} body is {len(body)} chars, "
            f"minimum is {BODY_MIN_CHARS}. Stub skills are rejected."
        )
    _check_required_sections(body)

    return SkillSpec(
        id=skill_id,
        version=version,
        name=str(display_name),
        description=description,
        category=category,
        sensitive_domain=sensitive_domain,
        requires_user_context=requires_user_context,
        cost_estimate=cost_estimate,
        default_voice_neutral=default_voice_neutral,
        body=body,
        md_path=str(p.resolve()),
        requires_credentials=requires_credentials,
    )
