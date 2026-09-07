"""MCP auth helpers (v3.5.0).

The MCP server uses the user's existing access-token cookie.
There is no separate service-token concept. If the cookie is
valid AND the user has explicitly granted access to this MCP
client (via /api/mcp/grant), the tool call is allowed.

Hard rules (enforced + tested in test_mcp.py):
1. No `MCP_API_KEY` env var is read.
2. No `Authorization: Bearer` header is accepted.
3. No `X-API-Key` header is accepted.
4. The capability is per-client, set via cookie, expires 24h.
5. Revocation is instant.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from typing import Final


# The capability cookie name. Distinct from the access-token
# cookie so a stolen MCP capability can't be used to log into
# the web UI.
MCP_CAPABILITY_COOKIE: Final[str] = "twin_mcp_capability"

# Cookie lifetime. 24 hours — long enough for a work session,
# short enough that a forgotten grant doesn't linger.
MCP_CAPABILITY_TTL_SECONDS: Final[int] = 24 * 60 * 60

# Cookie signing secret. Derived from the JWT secret so a
# compromise of the JWT secret also compromises the MCP
# capability (one secret, one security model).
MCP_COOKIE_SECRET_SOURCE: Final[str] = "TWIN_JWT_SECRET"


def derive_mcp_secret() -> str:
    """Derive the MCP cookie signing secret. Returns a stable
    per-deployment key. If the JWT secret is missing, returns
    a clearly-insecure placeholder (and the caller should
    refuse to start in production)."""
    jwt_secret = os.environ.get(MCP_COOKIE_SECRET_SOURCE, "")
    if not jwt_secret:
        # Don't silently default to "secret" — the server should
        # require a real secret. The caller is responsible for
        # raising in production.
        return "INSECURE-DEFAULT-DO-NOT-USE-IN-PROD"
    return hashlib.sha256(
        (jwt_secret + ":mcp_capability").encode("utf-8")
    ).hexdigest()


def make_capability_token(
    *,
    user_id: str,
    client_name: str,
    granted_tools: list[str] | None = None,
) -> str:
    """Sign a capability token for a (user, client) pair. The
    token contains the user_id, client_name, and grant time;
    the server re-validates it on every tool call.

    `granted_tools` is the list of tool names the user allowed.
    If None, the default 6 tools are granted.
    """
    import json
    secret = derive_mcp_secret()
    payload = {
        "uid": user_id,
        "client": client_name,
        "tools": granted_tools or DEFAULT_TOOL_NAMES,
        "iat": int(time.time()),
    }
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    sig = hmac.new(
        secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256
    ).hexdigest()[:32]
    return f"{body}|{sig}"


def parse_capability_token(token: str) -> dict | None:
    """Parse a capability token. Returns the payload dict, or
    None if the token is invalid / tampered / expired."""
    import json
    if not token or "|" not in token:
        return None
    body, sig = token.rsplit("|", 1)
    expected_sig = hmac.new(
        derive_mcp_secret().encode("utf-8"),
        body.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return None
    # Check expiration (24h after issue)
    iat = payload.get("iat", 0)
    if int(time.time()) - iat > MCP_CAPABILITY_TTL_SECONDS:
        return None
    return payload


# The default 6 tools. The user can disable any of them.
DEFAULT_TOOL_NAMES: Final[list[str]] = [
    "send_message",
    "search_memories",
    "get_persona",
    "generate_image",
    "list_conversations",
    "export",
]


# Tools that are explicitly FORBIDDEN. The MCP server MUST NOT
# expose these, even with user permission. These are the
# destructive / privacy-sensitive tools.
FORBIDDEN_TOOLS: Final[frozenset[str]] = frozenset({
    "delete_account",
    "read_refresh_tokens",
    "change_password",
    "update_email",
    "export_tokens",  # never expose token material
})


def is_tool_allowed(tool_name: str) -> bool:
    """True if the tool is in the default 6 AND not in the
    forbidden list. The user can disable a default tool via
    the per-user `mcp_disabled_tools` column."""
    if tool_name in FORBIDDEN_TOOLS:
        return False
    return tool_name in DEFAULT_TOOL_NAMES


def tool_is_disabled_for_user(disabled: list[str] | None, tool_name: str) -> bool:
    """True if the user has disabled this specific tool."""
    if not disabled:
        return False
    return tool_name in disabled
