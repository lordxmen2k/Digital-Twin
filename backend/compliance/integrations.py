"""Integration registry (v4.7.0).

The closed set of services the butler can integrate with via
user-supplied personal tokens. This is the registry; the
credentials vault stores the encrypted tokens; the skill runner
checks the registry to know which services are allowed.

Why a closed set?
- The butler only ships 5 pre-defined integration skills in
  v4.7.0 (Spotify, Strava, Notion, Todoist, Pocket). Each one
  is a real, reviewed SKILL.md. We do NOT auto-generate skills
  from arbitrary user keys — that would be an LLM writing
  its own security surface, which is a trust violation.
- Adding a new integration requires a code change: a SKILL.md
  (audited for scope), an entry here (audited for the public
  API), and tests. The SkillEvaluator's proposal flow can
  PROPOSE a new integration (3+ similar requests), but the
  proposal still needs a human (us) to actually add it.

What each entry has:
- service_id: machine name, snake_case
- display_name: human-readable, used in the UI
- key_format_hint: short string the user can match against the
  service's docs to know they're pasting the right thing
- scope_description: what the butler will do with the connection
  (e.g. "read your recently-played music"). The user sees this
  before they paste the key.
- base_url: the canonical public API base. Used by the skill
  runner to make outbound calls.
- max_calls_per_invocation: rate-limit per skill run. Defaults
  to 5 (enough for one user request, not enough to silently
  scrape).
- sensitive_domain: audit tag. ALWAYS "third-party-data" for
  integration skills (it tells the refusal audit log that the
  output is derived from a 3rd-party API the user authorized).

Hard rules (enforced + tested in test_integrations_registry.py):
1. service_id is unique across the registry
2. service_id is snake_case, lowercase, 3-40 chars
3. base_url starts with https://
4. key_format_hint is non-empty (user-facing)
5. scope_description is non-empty (user-facing)
6. sensitive_domain is "third-party-data" (the audit tag)
7. max_calls_per_invocation is in [1, 10]
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Final


# ---------------------------------------------------------------------------
# Data class
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class IntegrationSpec:
    service_id: str
    display_name: str
    key_format_hint: str
    scope_description: str
    base_url: str
    max_calls_per_invocation: int = 5
    sensitive_domain: str = "third-party-data"
    # v5.2.0: marks services that need OAuth. False = the user
    # pastes a personal access token (v4.7.0 flow, still works).
    # True = the butler walks the user through an OAuth dance
    # (v5.2.0 flow).
    uses_oauth: bool = False
    # v5.2.0: OAuth-specific config. Only meaningful when
    # uses_oauth is True. authorize_url + token_url are the
    # OAuth provider's endpoints. client_id is the
    # butler's registered app ID. scope is the comma-separated
    # list of OAuth scopes the butler requests (READ-ONLY).
    authorize_url: str = ""
    token_url: str = ""
    client_id: str = ""
    scope: str = ""


# ---------------------------------------------------------------------------
# Registry — the 5 v4.7.0 integrations
# ---------------------------------------------------------------------------

# Spotify: music taste + recently-played + top tracks
# v5.2.0: uses OAuth (Authorization Code with PKCE). The
# user clicks "Connect Spotify" and the butler handles the
# dance. Personal tokens still work as a fallback for users
# who don't want to OAuth.
SPOTIFY = IntegrationSpec(
    service_id="spotify",
    display_name="Spotify",
    key_format_hint=(
        "Or paste a personal access token from your Spotify "
        "developer dashboard (starts with 'BQ')."
    ),
    scope_description=(
        "Read your recently-played music, top tracks, and saved "
        "albums. The butler will pick 3 mood-based recommendations "
        "and never post anything to your account or change your "
        "playback."
    ),
    base_url="https://api.spotify.com/v1",
    max_calls_per_invocation=3,
    uses_oauth=True,
    authorize_url="https://accounts.spotify.com/authorize",
    token_url="https://accounts.spotify.com/api/token",
    client_id="",  # set via env: SPOTIFY_CLIENT_ID
    scope="user-read-recently-played,user-top-read,user-library-read",
)

# Strava: activity / exercise history
# v5.2.0: uses OAuth (Authorization Code). Personal tokens
# still work as a fallback.
STRAVA = IntegrationSpec(
    service_id="strava",
    display_name="Strava",
    key_format_hint=(
        "Or paste a personal access token from Strava Settings > API "
        "(about 40 characters of alphanumeric)."
    ),
    scope_description=(
        "Read your last 5 activities (run, ride, walk) and "
        "summarize them in a couple of sentences. No health "
        "claims, no data shared with anyone, no auto-posts."
    ),
    base_url="https://www.strava.com/api/v3",
    max_calls_per_invocation=2,
    uses_oauth=True,
    authorize_url="https://www.strava.com/oauth/authorize",
    token_url="https://www.strava.com/oauth/token",
    client_id="",  # set via env: STRAVA_CLIENT_ID
    scope="read,activity:read_all",
)

# Notion: notes / pages the user has access to
NOTION = IntegrationSpec(
    service_id="notion",
    display_name="Notion",
    key_format_hint=(
        "An internal integration token from your Notion workspace. "
        "Starts with 'secret_' and is about 50 characters."
    ),
    scope_description=(
        "Search your Notion pages the integration has been shared "
        "with, and return the top 3 by recency + relevance to the "
        "current conversation. Read-only; the butler never writes "
        "to Notion."
    ),
    base_url="https://api.notion.com/v1",
    max_calls_per_invocation=3,
)

# Todoist: today's tasks
TODOIST = IntegrationSpec(
    service_id="todoist",
    display_name="Todoist",
    key_format_hint=(
        "A personal API token from Todoist Settings > Integrations. "
        "About 40 characters of alphanumeric."
    ),
    scope_description=(
        "Read your tasks due today and any overdue. The butler will "
        "give you a 'here's what's on your plate' summary. No "
        "task creation, no completion, no sharing."
    ),
    base_url="https://api.todoist.com/rest/v2",
    max_calls_per_invocation=2,
)

# Pocket: unread read-later items
# v5.2.0: uses OAuth (Pocket's flow — request token + authorize +
# access token). Personal tokens still work as a fallback.
POCKET = IntegrationSpec(
    service_id="pocket",
    display_name="Pocket",
    key_format_hint=(
        "Or paste a Pocket consumer key from your Pocket developer "
        "dashboard."
    ),
    scope_description=(
        "List your unread Pocket items and surface the top 3 by "
        "recency. No archiving, no favoriting, no sharing."
    ),
    base_url="https://getpocket.com/v3",
    max_calls_per_invocation=2,
    uses_oauth=True,
    authorize_url="https://getpocket.com/auth/authorize",
    token_url="https://getpocket.com/v3/oauth/request",
    client_id="",  # set via env: POCKET_CONSUMER_KEY
    scope="read",
)


# The closed registry
INTEGRATION_REGISTRY: Final[tuple[IntegrationSpec, ...]] = (
    SPOTIFY,
    STRAVA,
    NOTION,
    TODOIST,
    POCKET,
)


# ---------------------------------------------------------------------------
# Lookups (pure)
# ---------------------------------------------------------------------------

def get_integration(service_id: str) -> IntegrationSpec | None:
    """Pure: return the IntegrationSpec for a service_id, or None."""
    for spec in INTEGRATION_REGISTRY:
        if spec.service_id == service_id:
            return spec
    return None


def is_valid_service_id(service_id: str) -> bool:
    """Pure: is this a known service_id? Used by the credentials
    API to reject unknown services before storing anything."""
    return get_integration(service_id) is not None


def list_service_ids() -> tuple[str, ...]:
    """Pure: all valid service_ids. Used by the SKILL.md loader
    to validate `requires_credentials` values."""
    return tuple(spec.service_id for spec in INTEGRATION_REGISTRY)


# ---------------------------------------------------------------------------
# Validation (used by tests + the credentials API on POST)
# ---------------------------------------------------------------------------

import re

_SERVICE_ID_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^[a-z][a-z0-9_]{2,39}$"
)


def validate_integration_spec(spec: IntegrationSpec) -> str | None:
    """Pure: return an error message if the spec is invalid, else None.
    Used by tests + future 'add a new integration' code paths."""
    if not _SERVICE_ID_PATTERN.match(spec.service_id):
        return f"service_id {spec.service_id!r} must be snake_case, 3-40 chars"
    if not spec.key_format_hint.strip():
        return "key_format_hint must be non-empty"
    if not spec.scope_description.strip():
        return "scope_description must be non-empty"
    if not spec.base_url.startswith("https://"):
        return f"base_url must start with https:// (got {spec.base_url!r})"
    if spec.sensitive_domain != "third-party-data":
        return (
            f"sensitive_domain must be 'third-party-data' (got "
            f"{spec.sensitive_domain!r})"
        )
    if not (1 <= spec.max_calls_per_invocation <= 10):
        return (
            f"max_calls_per_invocation must be in [1, 10] (got "
            f"{spec.max_calls_per_invocation})"
        )
    # v5.2.0: OAuth integrations must have authorize_url +
    # token_url. client_id is read from env at runtime (so
    # tests don't need a real client_id). scope is optional
    # but if set must be non-empty.
    if spec.uses_oauth:
        if not spec.authorize_url.startswith("https://"):
            return (
                f"authorize_url must start with https:// when "
                f"uses_oauth is True (got {spec.authorize_url!r})"
            )
        if not spec.token_url.startswith("https://"):
            return (
                f"token_url must start with https:// when "
                f"uses_oauth is True (got {spec.token_url!r})"
            )
        if spec.scope and "," in spec.scope and len(spec.scope) > 500:
            return "scope is too long (max 500 chars)"
    return None
