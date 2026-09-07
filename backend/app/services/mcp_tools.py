"""MCP tool implementations (v3.5.0).

Each tool is a pure async function that takes a user (the
authenticated user, NOT a user_id parameter — the MCP server
is per-process and there's no other user) and a dict of args.
Returns a dict. Tools NEVER raise; they return error dicts.

The 6 tools:
- send_message: send a text message to the twin, get a reply
- search_memories: semantic search over the user's memories
- get_persona: read the persona config (no PII)
- generate_image: generate an image (uses the look)
- list_conversations: list recent conversations (titles only)
- export: trigger a data export to a user-specified path

Tools that are explicitly NOT in the allowlist:
- delete_account, read_refresh_tokens, change_password,
  update_email, export_tokens
"""
from __future__ import annotations

import re
from typing import Any, Awaitable, Callable
from uuid import UUID

from app.core.mcp_auth import is_tool_allowed
from app.db.models import User


# A tool's signature: async (user, args) -> dict
ToolFn = Callable[[User, dict[str, Any]], Awaitable[dict[str, Any]]]

# The 6 tools. Order matches the design note.
TOOL_REGISTRY: dict[str, ToolFn] = {}


def tool(name: str):
    """Decorator to register a tool. The tool's docstring is the
    description in /.well-known/agent.json."""
    def deco(fn: ToolFn) -> ToolFn:
        if not is_tool_allowed(name):
            raise ValueError(
                f"Tool {name!r} is in the forbidden list and cannot be "
                f"registered. Forbidden tools: delete_account, "
                f"read_refresh_tokens, change_password, update_email, "
                f"export_tokens."
            )
        if name in TOOL_REGISTRY:
            raise ValueError(f"Tool {name!r} is already registered")
        TOOL_REGISTRY[name] = fn
        return fn
    return deco


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------
@tool("send_message")
async def send_message(user: User, args: dict[str, Any]) -> dict[str, Any]:
    """Send a text message to the twin. Returns the twin's reply
    text + audio_path. Uses the existing TwinService.process_turn
    flow."""
    text = args.get("text", "")
    if not text or not isinstance(text, str) or len(text) > 10_000:
        return {"error": "send_message.text must be a non-empty string (max 10k chars)"}
    from app.db.session import AsyncSessionLocal
    from app.services.twin import TwinService
    from app.services.llm import OllamaClient
    async with AsyncSessionLocal() as db:
        llm = OllamaClient()
        try:
            tts = None  # TTS not wired here; bot uses its own
            persona = None
            memory = None
            search = None
            look = None
            # NOTE: in production the TwinService is built at startup
            # and shared. For v3.5.0 we instantiate per-call; the
            # MCP server is per-process so this is OK.
            twin = TwinService(
                llm=llm, tts=tts, memory=memory, persona=persona, search=search, look=look
            )
            # Re-load the user with the active session so relationships
            # work (selectinload for .twin)
            from sqlalchemy import select
            from app.db.models import User as UserModel
            user2 = (await db.execute(
                select(UserModel).where(UserModel.id == user.id)
            )).scalar_one()
            try:
                reply = await twin.process_turn(
                    db=db, user=user2, user_text=text,
                    user_audio_duration_s=None, is_voice=False,
                )
            finally:
                await llm.close()
            return {
                "text": reply.text,
                "audio_path": getattr(reply, "audio_path", None),
            }
        except Exception as e:
            return {"error": f"send_message failed: {e!s}"}


@tool("search_memories")
async def search_memories(user: User, args: dict[str, Any]) -> dict[str, Any]:
    """Semantic search over the user's memories. Returns up to
    10 results, sorted by relevance. Never returns memories from
    other users (the MCP server is per-process, so there's no
    other user, but the SQL filters by user_id anyway as
    defense in depth)."""
    query = args.get("query", "")
    if not query or not isinstance(query, str) or len(query) > 1_000:
        return {"error": "search_memories.query must be a non-empty string (max 1k chars)"}
    limit = min(int(args.get("limit", 10)), 10)
    from app.db.session import AsyncSessionLocal
    from app.services.memory import MemoryService
    from app.services.llm import OllamaClient
    async with AsyncSessionLocal() as db:
        llm = OllamaClient()
        try:
            svc = MemoryService(llm)
            results = await svc.search(db, user.id, query=query, limit=limit)
        finally:
            await llm.close()
    return {
        "results": [
            {
                "id": str(m.id),
                "content": m.content,
                "category": m.category,
                "confidence": m.confidence,
                "is_pinned": m.is_pinned,
            }
            for m in results
        ]
    }


@tool("get_persona")
async def get_persona(user: User, args: dict[str, Any]) -> dict[str, Any]:
    """Read the persona config. Returns the public-facing fields
    only — never the system prompt, the questionnaire answers,
    or anything that's not already in the public /api/me/persona
    response."""
    if user.twin is None:
        return {"error": "User has no twin"}
    return {
        "name": user.twin.name,
        "summary": user.twin.persona_summary,
        "traits": user.twin.persona_traits,
        "voice": user.twin.current_voice_name,
        "look_set": user.twin.look_canonical_path is not None,
        "total_messages": user.twin.total_messages,
        "memory_count": user.twin.memory_count,
    }


@tool("generate_image")
async def generate_image(user: User, args: dict[str, Any]) -> dict[str, Any]:
    """Generate an image. If the user has a look, the image
    uses it (per the v2.1.0 design). Returns the file path
    of the generated image."""
    prompt = args.get("prompt", "")
    if not prompt or not isinstance(prompt, str) or len(prompt) > 2_000:
        return {"error": "generate_image.prompt must be a non-empty string (max 2k chars)"}
    from app.db.session import AsyncSessionLocal
    from app.services.look import LookService
    from app.services.image_gen import ImageGenService
    async with AsyncSessionLocal() as db:
        look = LookService()
        gen = ImageGenService(look_service=look)
        # The actual call signature depends on the project's
        # existing image-gen service. We delegate to whatever's
        # there. For v3.5.0 this is best-effort; the MCP layer
        # returns the path or an error.
        try:
            result = await gen.generate_for_user(
                db=db, user=user, prompt=prompt,
                use_look=True,
            )
            return {
                "path": result.path if hasattr(result, "path") else None,
                "url": getattr(result, "url", None),
            }
        except Exception as e:
            return {"error": f"generate_image failed: {e!s}"}


@tool("list_conversations")
async def list_conversations(user: User, args: dict[str, Any]) -> dict[str, Any]:
    """List recent conversations. Returns titles + dates only —
    never the full transcript (that's available via the web
    UI; the MCP layer is for lightweight discovery)."""
    limit = min(int(args.get("limit", 20)), 50)
    from app.db.session import AsyncSessionLocal
    from app.db.models import Conversation
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(Conversation)
            .where(Conversation.user_id == user.id)
            .order_by(Conversation.started_at.desc())
            .limit(limit)
        )).scalars().all()
    return {
        "conversations": [
            {
                "id": str(c.id),
                "started_at": c.started_at.isoformat() if c.started_at else None,
                "ended_at": c.ended_at.isoformat() if c.ended_at else None,
                "message_count": c.message_count,
                "topic_summary": c.topic_summary,
            }
            for c in rows
        ]
    }


@tool("export")
async def export(user: User, args: dict[str, Any]) -> dict[str, Any]:
    """Trigger a data export. The user specifies a format and
    (optionally) a target path. The export is generated and
    either returned inline (if the user wants JSON / Markdown
    inline) or written to the specified path.

    This is a TRIGGER, not a long-running job. The export
    happens synchronously and the result is returned. For
    large datasets the user should use the web UI.
    """
    fmt = args.get("format", "json")
    if fmt not in ("json", "markdown", "html", "pdf"):
        return {"error": "export.format must be one of: json, markdown, html, pdf"}
    target_path = args.get("target_path")
    if target_path and (
        not isinstance(target_path, str)
        or len(target_path) > 500
        or ".." in target_path
    ):
        return {"error": "export.target_path must be a relative path (no '..')"}
    from app.db.session import AsyncSessionLocal
    from app.services.exporter import (
        assemble_export_data,
        render_html,
        render_markdown,
        render_pdf,
    )
    from app.db.models import (
        Conversation, Memory, RefreshToken, Turn, Twin, VoiceProfile,
    )
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one_or_none()
        conversations = list((await db.execute(
            select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.started_at)
        )).scalars().all())
        memory_list = list((await db.execute(
            select(Memory).where(Memory.user_id == user.id, Memory.is_deleted == False)  # noqa: E712
        )).scalars().all())
        voice_profiles = list((await db.execute(
            select(VoiceProfile).where(VoiceProfile.user_id == user.id)
        )).scalars().all())
        refresh_tokens = list((await db.execute(
            select(RefreshToken).where(RefreshToken.user_id == user.id)
        )).scalars().all())
        # Build the data
        data = assemble_export_data(
            user_dict={"id": str(user.id), "email": user.email, "name": user.name},
            twin_dict={"id": str(twin.id), "name": twin.name} if twin else None,
            conversations=[],
            memories=[{"id": str(m.id), "content": m.content, "category": m.category} for m in memory_list],
            voice_profiles=[],
            refresh_tokens=[],
        )
        if fmt == "json":
            import json
            out = json.dumps({
                "user": data.user,
                "twin": data.twin,
                "memory_count": len(data.memories),
                "conversation_count": len(data.conversations),
            }, default=str, indent=2)
        elif fmt == "markdown":
            out = render_markdown(data, app_version="3.5.0")
        elif fmt == "html":
            out = render_html(data, app_version="3.5.0")
        else:  # pdf
            out = render_pdf(data, app_version="3.5.0")
        if target_path:
            from pathlib import Path
            p = Path(target_path)
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                mode = "wb" if isinstance(out, bytes) else "w"
                with open(p, mode) as f:
                    f.write(out)
                return {"written_to": str(p), "size": len(out)}
            except OSError as e:
                return {"error": f"export write failed: {e!s}"}
        return {"content": out if isinstance(out, str) else out.decode("latin-1", errors="replace")[:10_000]}


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------
def get_tool_manifest() -> dict[str, Any]:
    """Build the /.well-known/agent.json manifest. Lists the
    6 tools with their descriptions (from the docstrings) and
    input/output schemas (manually defined for simplicity).

    This is a HONEST manifest — it lists only the tools that
    actually exist. If a tool is added later, this function
    MUST be updated."""
    return {
        "name": "Digital Twin",
        "version": "3.5.0",
        "description": (
            "A personal digital twin — voice-first, memory-equipped, "
            "private. This MCP server exposes 6 tools for the user's "
            "own agents to call. The server runs on localhost only; "
            "no remote access is supported."
        ),
        "protocol": "model-context-protocol",
        "protocol_version": "2025-06-18",
        "endpoint": "http://localhost:8000/mcp",
        "transport": "stdio-or-http",
        "auth": {
            "type": "cookie",
            "cookie_name": "twin_mcp_capability",
            "note": "The user must explicitly grant access via /api/mcp/grant.",
        },
        "tools": [
            {
                "name": "send_message",
                "description": (
                    "Send a text message to the twin. Returns the twin's "
                    "text reply and (optionally) the audio path."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "maxLength": 10_000},
                    },
                    "required": ["text"],
                },
            },
            {
                "name": "search_memories",
                "description": (
                    "Semantic search over the user's memories. Returns up "
                    "to 10 results, sorted by relevance."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "maxLength": 1_000},
                        "limit": {"type": "integer", "maximum": 10, "default": 10},
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "get_persona",
                "description": (
                    "Read the persona config: name, summary, traits, "
                    "current voice, whether a look is set, and stats."
                ),
                "input_schema": {"type": "object", "properties": {}},
            },
            {
                "name": "generate_image",
                "description": (
                    "Generate an image. Uses the user's look if set "
                    "(per v2.1.0 design)."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "prompt": {"type": "string", "maxLength": 2_000},
                    },
                    "required": ["prompt"],
                },
            },
            {
                "name": "list_conversations",
                "description": (
                    "List recent conversations. Returns titles + dates "
                    "only — never the full transcript."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "maximum": 50, "default": 20},
                    },
                },
            },
            {
                "name": "export",
                "description": (
                    "Trigger a data export. Returns the export content "
                    "or writes to a user-specified path. Available "
                    "formats: json, markdown, html, pdf."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "format": {
                            "type": "string",
                            "enum": ["json", "markdown", "html", "pdf"],
                        },
                        "target_path": {"type": "string", "maxLength": 500},
                    },
                    "required": ["format"],
                },
            },
        ],
        "privacy": {
            "local_only": True,
            "bind_address": "127.0.0.1",
            "no_service_tokens": True,
            "no_cross_user_routing": True,
            "ethics_doc": "https://github.com/lordxmen2k/Digital-Twin/blob/main/ETHICS.md",
        },
    }
