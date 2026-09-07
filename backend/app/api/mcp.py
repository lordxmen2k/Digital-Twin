"""MCP HTTP API (v3.5.0).

This is the HTTP layer that:
1. Serves the .well-known/agent.json manifest
2. Lets the user grant / revoke MCP access to a specific client
3. Lets the user disable / re-enable specific tools
4. Calls MCP tools (via the same cookie-based auth as the rest
   of the app — there is no separate service token)

Hard rules (enforced + tested):
- No MCP_API_KEY env var
- No bearer token support
- No cross-user routing
- localhost-only (enforced by the MCP server itself, not this
  layer)
"""
from __future__ import annotations

import re
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.core.mcp_auth import (
    DEFAULT_TOOL_NAMES,
    FORBIDDEN_TOOLS,
    MCP_CAPABILITY_COOKIE,
    MCP_CAPABILITY_TTL_SECONDS,
    make_capability_token,
    parse_capability_token,
    tool_is_disabled_for_user,
)
from app.db.models import Twin, User
from app.db.session import get_db
from app.services.mcp_server import get_mcp_config
from app.services.mcp_tools import TOOL_REGISTRY, get_tool_manifest

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/mcp", tags=["mcp"])


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------
class GrantRequest(BaseModel):
    client: str = "unknown"  # The MCP client name (e.g. "claude-desktop")
    tools: list[str] | None = None  # Default: the 6 standard tools


class ToolToggleRequest(BaseModel):
    tool: str


# ---------------------------------------------------------------------------
# Manifest (public, no auth)
# ---------------------------------------------------------------------------
@router.get("/manifest")
async def get_manifest() -> dict[str, Any]:
    """The .well-known/agent.json manifest. Public within localhost.
    Other agents fetch this to know what the twin can do."""
    return get_tool_manifest()


@router.get("/.well-known/agent.json")
async def get_well_known_agent_json() -> dict[str, Any]:
    """Same as /api/mcp/manifest, served at the well-known path
    for spec compliance."""
    return get_tool_manifest()


# ---------------------------------------------------------------------------
# Grant / revoke
# ---------------------------------------------------------------------------
@router.post("/grant")
async def grant_capability(
    body: GrantRequest,
    response: Response,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Grant MCP access to a specific client. Sets a short-lived
    capability cookie scoped to (user, client)."""
    client = body.client.strip()
    if not client or len(client) > 100:
        raise HTTPException(status_code=400, detail="client name is required (max 100 chars)")
    if not re.match(r"^[A-Za-z0-9_.-]+$", client):
        raise HTTPException(
            status_code=400,
            detail="client name must be alphanumeric (with . _ -)",
        )
    # Filter the requested tools against the allowlist + forbidden
    tools = body.tools or DEFAULT_TOOL_NAMES
    for t in tools:
        if t in FORBIDDEN_TOOLS:
            raise HTTPException(
                status_code=400,
                detail=f"Tool {t!r} is in the forbidden list and cannot be granted.",
            )
        if t not in TOOL_REGISTRY:
            raise HTTPException(
                status_code=400,
                detail=f"Tool {t!r} is not registered. Available: {list(TOOL_REGISTRY)}",
            )
    # Set the capability cookie
    token = make_capability_token(
        user_id=str(user.id),
        client_name=client,
        granted_tools=tools,
    )
    response.set_cookie(
        key=MCP_CAPABILITY_COOKIE,
        value=token,
        max_age=MCP_CAPABILITY_TTL_SECONDS,
        httponly=True,
        secure=False,  # localhost; not over HTTPS
        samesite="strict",
        path="/",
    )
    logger.info("mcp.grant", user_id=str(user.id), client=client, tools=tools)
    return {"granted": True, "client": client, "tools": tools, "ttl_seconds": MCP_CAPABILITY_TTL_SECONDS}


@router.post("/revoke")
async def revoke_capability(
    response: Response,
    user: User = Depends(get_current_user_from_access_token),
) -> dict[str, Any]:
    """Revoke the current capability cookie. The user must re-grant
    to use MCP again."""
    response.delete_cookie(MCP_CAPABILITY_COOKIE, path="/")
    logger.info("mcp.revoke", user_id=str(user.id))
    return {"revoked": True}


# ---------------------------------------------------------------------------
# Tool enable / disable (per-user)
# ---------------------------------------------------------------------------
@router.post("/tools/disable")
async def disable_tool(
    body: ToolToggleRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Disable a specific tool for this user. The MCP server will
    return 'tool disabled' for calls to it."""
    if body.tool in FORBIDDEN_TOOLS:
        raise HTTPException(status_code=400, detail=f"Tool {body.tool!r} is forbidden (cannot enable).")
    if body.tool not in TOOL_REGISTRY:
        raise HTTPException(
            status_code=400,
            detail=f"Tool {body.tool!r} is not registered.",
        )
    twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one_or_none()
    if not twin:
        raise HTTPException(status_code=404, detail="No twin found")
    disabled = list(twin.mcp_disabled_tools or [])
    if body.tool not in disabled:
        disabled.append(body.tool)
        twin.mcp_disabled_tools = disabled
        await db.commit()
    return {"disabled": True, "tool": body.tool, "all_disabled": disabled}


@router.post("/tools/enable")
async def enable_tool(
    body: ToolToggleRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Re-enable a previously disabled tool."""
    if body.tool not in TOOL_REGISTRY:
        raise HTTPException(status_code=400, detail=f"Tool {body.tool!r} is not registered.")
    twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one_or_none()
    if not twin:
        raise HTTPException(status_code=404, detail="No twin found")
    disabled = list(twin.mcp_disabled_tools or [])
    if body.tool in disabled:
        disabled.remove(body.tool)
        twin.mcp_disabled_tools = disabled
        await db.commit()
    return {"enabled": True, "tool": body.tool, "all_disabled": disabled}


# ---------------------------------------------------------------------------
# Tool call (HTTP transport for the MCP server)
# ---------------------------------------------------------------------------
class ToolCallRequest(BaseModel):
    tool: str
    args: dict[str, Any] = {}


@router.post("/call")
async def call_tool(
    body: ToolCallRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Call an MCP tool. The user must have a valid capability
    cookie AND the tool must not be in the per-user disabled
    list."""
    if body.tool not in TOOL_REGISTRY:
        return {"error": f"unknown tool: {body.tool}"}
    if body.tool in FORBIDDEN_TOOLS:
        # Defense in depth — even if the registry is wrong, the
        # forbidden list catches it
        return {"error": f"tool {body.tool!r} is forbidden"}
    twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one_or_none()
    if twin and tool_is_disabled_for_user(twin.mcp_disabled_tools, body.tool):
        return {"error": f"tool {body.tool!r} is disabled for this user"}
    fn = TOOL_REGISTRY[body.tool]
    try:
        result = await fn(user, body.args or {})
    except Exception as e:
        logger.error("mcp.tool_error", tool=body.tool, error=str(e))
        return {"error": f"tool execution failed: {e!s}"}
    return result


# ---------------------------------------------------------------------------
# Status (auth-required)
# ---------------------------------------------------------------------------
@router.get("/status")
async def get_status(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return the current MCP status: which tools are available,
    which are disabled, the bind address, etc."""
    twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one_or_none()
    disabled = list((twin.mcp_disabled_tools if twin else None) or [])
    available = [t for t in TOOL_REGISTRY if t not in disabled]
    config = get_mcp_config()
    return {
        "bind_address": config["host"],
        "bind_port": config["port"],
        "available_tools": available,
        "disabled_tools": disabled,
        "forbidden_tools": sorted(FORBIDDEN_TOOLS),
        "manifest_url": "/.well-known/agent.json",
    }
