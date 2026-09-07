# v3.5.0 — MCP server + A2A capability manifest (DESIGN NOTE)

**Status:** Proposed. Build starts after this note is signed off.

## What this feature is

The Digital Twin backend exposes a **Model Context Protocol
(MCP) server** that other agents on the user's own machine can
call. The user can plug their twin into Claude Desktop, Cursor,
Continue.dev, Aider, or any other MCP-aware tool. The agents
get tools like `send_message`, `search_memories`, `get_persona`,
`generate_image`, `list_conversations`, and `export`.

A **`.well-known/agent.json`** manifest describes the twin's
capabilities for Agent-to-Agent (A2A) discovery. This is the
file other agents fetch to know what the twin can do.

The whole point: **the user's own agents on the user's own
machine** can talk to the twin, with the user's explicit consent
on every tool call.

## Why this feature

The user has been building a private, personal twin. The next
logical step is letting the user's *other* tools talk to it —
their editor assistant, their research agent, their calendar
agent. Right now the twin is locked behind the Telegram bot
and the web UI. MCP opens it up to the rest of the user's stack.

## Why this is the highest-risk feature in v3.0

Three risks, each one a way to leak the user's data or betray
their trust:

1. **Bind to 0.0.0.0 by accident.** If the MCP server binds to
   the LAN IP, anyone on the user's network can hit it. The
   server has access to EVERYTHING — the twin's persona, all
   the user's memories, the export endpoint, the
   image-generation pipeline.
2. **Issue service tokens.** If we mint long-lived API tokens
   for "external" agents to call the twin, those tokens can
   leak, be phished, or be reused by an agent the user no
   longer trusts. Once a token is out, it's out.
3. **Cross-user routing.** If the MCP server is shared between
   users (e.g. a hosted service), and a malicious agent
   discovers another user's ID, they can call
   `search_memories(user_id=...)` and exfiltrate. The user said:
   "the user's own agents on the user's own machine only."

## The 5 hard constraints

### 1. **Localhost-only binding. Always.**

The MCP server MUST bind to `127.0.0.1` (or `[::1]` for IPv6).
NOT `0.0.0.0`. NOT the LAN IP. The default config has the
right value; the dev explicitly has to override it.

Enforcement:
- `app/services/mcp_server.py` reads `MCP_HOST` from env
- If `MCP_HOST` is unset, default is `127.0.0.1`
- If `MCP_HOST` is set to anything other than `127.0.0.1` or
  `::1` or `localhost`, the server **refuses to start** and
  exits with a clear error
- A startup self-check verifies the bind succeeded on
  `127.0.0.1` and fails on `0.0.0.0`
- A CI test fails the build if the default ever drifts from
  `127.0.0.1`

### 2. **No service tokens. Ever.**

The MCP server uses the user's existing auth (HttpOnly cookie
JWT) OR a one-shot approval. Specifically:

- A user can grant "editor access" to a specific MCP client
  by visiting `http://localhost:8000/api/mcp/grant?client=NAME`
  in their browser. This sets a short-lived (24h) capability
  cookie scoped to that client.
- There is no `MCP_API_KEY`. There is no long-lived bearer
  token. There is no way to mint a token from the CLI.
- If the user wants to revoke, they hit
  `http://localhost:8000/api/mcp/revoke?client=NAME`.

Enforcement:
- The MCP server reads ONLY the access-token cookie. No
  `Authorization: Bearer` header. No `X-API-Key` header.
- A code-search test fails the build if a `*_token` constant
  or `MCP_API_KEY` env var is added.

### 3. **No cross-user routing. The MCP server is per-process.**

The MCP server runs in the user's local backend process. It
sees the user as whoever's HttpOnly cookies are in the request.
There is no way to ask the MCP server "act as user X" — the
server only knows the one user the backend belongs to.

If the user is running the local backend, they ARE the user.
There's no other user to route to. The risk is that someone
in the future might "extract" the MCP server into a shared
service. The design note explicitly says: don't. The MCP
server is part of the local backend, period.

Enforcement:
- A code-search test fails the build if a function with `*user*`
  in the name takes a `user_id` parameter (i.e. the MCP layer
  doesn't accept user_id; it gets it from the auth context).

### 4. **Tool allowlist, not deny-list.**

The MCP server exposes exactly 6 tools. The user can disable
any of them via `http://localhost:8000/api/mcp/tools/<name>/disable`.

- `send_message` — send a message to the twin, get a reply
- `search_memories` — semantic search over the user's memories
- `get_persona` — read the persona config (no PII)
- `generate_image` — generate an image using the look
- `list_conversations` — list recent conversations (titles only)
- `export` — trigger a data export to a user-specified path

If the user disables a tool, the MCP server returns an error
"tool disabled" instead of the result. The disabled flag is
per-user, persisted in `twins.mcp_disabled_tools` (JSONB list).

NOT exposed (and never will be):
- `delete_account` — too destructive for an agent
- `read_refresh_tokens` — no security boundary needs this
- `change_password` — no agent should do this without UI
- `update_email` — same
- anything that mutates the persona without going through the
  normal LLM orchestrator

Enforcement:
- The 6 tools are the ONLY entries in `MCP_TOOLS`. A code-search
  test fails the build if a new tool is added without bumping
  the version and updating the manifest.

### 5. **`.well-known/agent.json` is honest.**

The capability manifest is fetched by other agents to know
what the twin can do. It MUST:
- List the 6 tools and their input/output schemas accurately
- Include the twin's name and persona summary
- Include the ETHICS.md refusal list
- NOT claim capabilities that aren't actually implemented
- NOT claim privacy properties that aren't enforced

The manifest is served at `/.well-known/agent.json` on the
backend (which itself is localhost-only). Other agents on the
machine can fetch it without auth (the manifest is public
within localhost). But the *tools* it lists all require auth.

## What is NOT in v3.5.0

- No `MCP_API_KEY` or any service-token concept
- No hosted MCP server (e.g. "give me a URL my agents can
  call from anywhere")
- No multi-tenant MCP server
- No federated discovery (the user's agent doesn't go
  looking for other users' twins)
- No agent-to-agent calls bypassing the local backend
- No `delete_account`, `read_refresh_tokens`, or
  `change_password` tools
- No background polling or push from the MCP server to
  other agents (pull only)

## Open questions for the user

1. **Tool allowlist OK?** Are the 6 tools the right starting
   point, or do you want fewer? (The minimum useful set is
   probably `send_message`, `search_memories`, `get_persona` —
   those 3. The other 3 are nice-to-have.)

2. **Manifest auth.** Should `/.well-known/agent.json` require
   auth, or is it OK to serve it without? My take: serve it
   without auth. The 6 tools it advertises are still auth-gated,
   and the manifest is useful for discovery.

3. **MCP version.** MCP is a moving spec. Should we pin to a
   specific protocol version, or use whatever the client
   supports? My take: pin to the current MCP version (2025-06-18
   or whatever's current at build time) and document it.

## Implementation order

1. `app/services/mcp_server.py` — the MCP server, 6 tools
2. `app/api/mcp.py` — the HTTP endpoints for tool enable/disable,
   grant/revoke, manifest serve
3. `app/services/mcp_tools.py` — the 6 tool implementations
4. `app/core/mcp_auth.py` — the per-client capability check
5. `app/main.py` — wire the router, add the `/.well-known/agent.json`
6. Tests:
   - Unit tests for each tool
   - Hard-guard tests for the 5 constraints
   - Integration test: start the server, connect, call a tool
   - CI test: `test_mcp_binds_to_localhost_only` — fails if
     the server starts on a non-loopback address

## Risk register

| Risk | Mitigation |
|------|------------|
| Bind to 0.0.0.0 | Hardcoded default, startup check, CI test |
| Service token minted accidentally | Code-search test, no `MCP_API_KEY` env |
| Cross-user routing | MCP server is per-process, no `user_id` param |
| New tools added without review | Allowlist test, version-bump required |
| Manifest lies about capabilities | Manually reviewed per version |
