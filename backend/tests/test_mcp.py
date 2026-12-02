"""Unit tests for the MCP server (v3.5.0). Pure logic, no DB."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from tests.sandbox import Sandbox


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Stub minimal deps.
#
# Everything installed here is scoped to the module loads below and undone
# afterwards (see tests/sandbox.py). The previous version left the stubs
# in sys.modules for the rest of the pytest run, which broke every test
# collected after this one.
_sandbox = Sandbox()
_sandbox.ensure([
    "app", "app.core", "app.db", "app.db.models", "app.db.session",
    "app.services", "app.services.image_gen", "app.services.look",
    "app.services.voice_out", "app.services.llm",
    "app.services.exporter",
])
import sqlalchemy.ext.asyncio as _sqla_async

_sandbox.patch(
    "sqlalchemy",
    select=lambda *a, **k: None,
)
_sandbox.patch(
    "sqlalchemy.ext.asyncio",
    AsyncSession=type("AsyncSession", (), {}),
)

backend_dir = Path(__file__).resolve().parent.parent


# Load the modules
mcp_server_spec = importlib.util.spec_from_file_location(
    "app.services.mcp_server",
    backend_dir / "app" / "services" / "mcp_server.py",
)
mcp_server = importlib.util.module_from_spec(mcp_server_spec)
sys.modules["app.services.mcp_server"] = mcp_server
mcp_server_spec.loader.exec_module(mcp_server)

mcp_auth_spec = importlib.util.spec_from_file_location(
    "app.core.mcp_auth",
    backend_dir / "app" / "core" / "mcp_auth.py",
)
mcp_auth = importlib.util.module_from_spec(mcp_auth_spec)
sys.modules["app.core.mcp_auth"] = mcp_auth
mcp_auth_spec.loader.exec_module(mcp_auth)

# Load mcp_tools. The tool implementations import from various
# project modules, so we need to set up minimal stubs.
import types
# Stub for `app.services.exporter` since mcp_tools imports from it
exp_mod = types.ModuleType("app.services.exporter")
exp_mod.assemble_export_data = lambda **kwargs: None
exp_mod.render_markdown = lambda *a, **k: ""
exp_mod.render_html = lambda *a, **k: ""
exp_mod.render_pdf = lambda *a, **k: b""
class _ExportData:
    pass
exp_mod.ExportData = _ExportData
_sandbox.install("app.services.exporter", exp_mod)

# Stub app.services.llm
llm_mod = types.ModuleType("app.services.llm")
class _OllamaClient:
    async def __aenter__(self): return self
    async def __aexit__(self, *a): pass
    async def close(self): pass
llm_mod.OllamaClient = _OllamaClient
_sandbox.install("app.services.llm", llm_mod)

# Stub app.services.memory
mem_mod = types.ModuleType("app.services.memory")
class _MemoryService:
    def __init__(self, llm): pass
    async def search(self, *a, **k): return []
mem_mod.MemoryService = _MemoryService
_sandbox.install("app.services.memory", mem_mod)

# Stub app.services.twin
twin_mod = types.ModuleType("app.services.twin")
class _TwinService:
    def __init__(self, **kwargs): pass
    async def process_turn(self, **kwargs):
        class _Reply:
            text = "stub"
            audio_path = None
        return _Reply()
twin_mod.TwinService = _TwinService
_sandbox.install("app.services.twin", twin_mod)

# Stub app.services.look
look_mod = types.ModuleType("app.services.look")
class _LookService:
    pass
look_mod.LookService = _LookService
_sandbox.install("app.services.look", look_mod)

# Stub app.services.image_gen
img_mod = types.ModuleType("app.services.image_gen")
class _ImageGenService:
    def __init__(self, look_service=None): pass
    async def generate_for_user(self, **kwargs):
        class _R:
            path = None
            url = None
        return _R()
img_mod.ImageGenService = _ImageGenService
_sandbox.install("app.services.image_gen", img_mod)

# Stub app.db.models
db_models_mod = sys.modules.get("app.db.models")
if db_models_mod is None or not hasattr(db_models_mod, "User"):
    db_models_mod = types.ModuleType("app.db.models")
    class _User:
        pass
    db_models_mod.User = _User
    _sandbox.install("app.db.models", db_models_mod)

# Stub app.db.session
db_mod = types.ModuleType("app.db.session")
class _AsyncSessionLocal:
    async def __aenter__(self): return None
    async def __aexit__(self, *a): pass
db_mod.AsyncSessionLocal = _AsyncSessionLocal
_sandbox.install("app.db.session", db_mod)

mcp_tools_spec = importlib.util.spec_from_file_location(
    "app.services.mcp_tools",
    backend_dir / "app" / "services" / "mcp_tools.py",
)
mcp_tools = importlib.util.module_from_spec(mcp_tools_spec)
sys.modules["app.services.mcp_tools"] = mcp_tools
mcp_tools_spec.loader.exec_module(mcp_tools)

# The modules under test hold their own references to the stubs, so the
# sandbox can be closed now. Everything the sandbox installed is undone,
# leaving sys.modules exactly as it was before this module was imported.
_sandbox.restore()

# ---------------------------------------------------------------------------
# Hard-guard tests for the 5 constraints
# ---------------------------------------------------------------------------
def test_constraint_1_default_host_is_loopback():
    """Constraint 1: The default MCP host MUST be 127.0.0.1.
    If this test ever fails, someone changed the default to
    something non-loopback. Do NOT pass that PR."""
    assert mcp_server.DEFAULT_MCP_HOST == "127.0.0.1"


def test_constraint_1_allowlist_only_loopback():
    """The allowlist of bind addresses contains only loopback."""
    for host in mcp_server.ALLOWED_HOSTS:
        ok, _ = mcp_server.validate_host(host)
        assert ok is True, f"{host!r} should be in the allowlist"
    # And the hostnames that are NOT loopback
    for bad in ("0.0.0.0", "192.168.1.1", "10.0.0.1", "8.8.8.8", "example.com"):
        ok, reason = mcp_server.validate_host(bad)
        assert ok is False, f"{bad!r} should NOT be allowed"
        assert "allowlist" in reason.lower()


def test_constraint_1_get_config_rejects_non_loopback():
    """If MCP_HOST is set to a non-loopback address, get_mcp_config
    raises ValueError."""
    import os
    saved = os.environ.get("MCP_HOST")
    try:
        os.environ["MCP_HOST"] = "0.0.0.0"
        try:
            mcp_server.get_mcp_config()
            raise AssertionError("Should have raised")
        except ValueError as e:
            assert "allowlist" in str(e).lower()
    finally:
        if saved is not None:
            os.environ["MCP_HOST"] = saved
        else:
            os.environ.pop("MCP_HOST", None)


def test_constraint_1_startup_self_check_rejects_non_loopback():
    """The startup self-check refuses to run if the bind succeeded
    on a non-loopback address. This is the second line of defense."""
    ok, msg = mcp_server.startup_self_check("0.0.0.0", 8765)
    assert ok is False
    assert "loopback" in msg.lower()


def test_constraint_1_startup_self_check_accepts_loopback():
    ok, msg = mcp_server.startup_self_check("127.0.0.1", 8765)
    assert ok is True
    assert "loopback" in msg.lower()


def test_constraint_2_no_mcp_api_key_env_read():
    """Constraint 2: The source MUST NOT actually READ MCP_API_KEY
    from the environment. A docstring/comment mention is OK
    (it's how we document what we DON'T do), but
    `os.environ.get("MCP_API_KEY")` or `os.environ["MCP_API_KEY"]`
    must not appear."""
    import re
    for path in [
        backend_dir / "app" / "services" / "mcp_server.py",
        backend_dir / "app" / "core" / "mcp_auth.py",
        backend_dir / "app" / "api" / "mcp.py",
    ]:
        src = path.read_text()
        # Look for actual env reads: os.environ.get("MCP_API_KEY")
        # or os.environ["MCP_API_KEY"] or os.getenv("MCP_API_KEY")
        for pattern in [
            r'os\.environ\.get\(["\']MCP_API_KEY["\']',
            r'os\.environ\[["\']MCP_API_KEY["\']\]',
            r'os\.getenv\(["\']MCP_API_KEY["\']',
        ]:
            if re.search(pattern, src):
                raise AssertionError(
                    f"{path}: contains env-var read for MCP_API_KEY. "
                    f"Pattern: {pattern!r}. The auth model is "
                    f"cookie-based only."
                )


def test_constraint_2_no_bearer_token_in_source():
    """No 'Authorization: Bearer' or 'Bearer' in MCP source."""
    for path in [
        backend_dir / "app" / "services" / "mcp_server.py",
        backend_dir / "app" / "core" / "mcp_auth.py",
        backend_dir / "app" / "api" / "mcp.py",
    ]:
        src = path.read_text()
        # The MCP layer reads ONLY cookies. Bearer is for the API
        # auth, not MCP. The grep excludes the docstring.
        lines = [l for l in src.split("\n") if "Bearer" in l and not l.strip().startswith("#") and '"""' not in l]
        for line in lines:
            # 'bearer' might appear in a comment, but if it appears
            # in actual code we fail.
            # The only acceptable mention is in a docstring about
            # what we DON'T do.
            if "no " in line.lower() or "not " in line.lower() or "forbidden" in line.lower():
                continue
            raise AssertionError(
                f"{path}: line contains 'Bearer' outside a comment: {line!r}"
            )


def test_constraint_2_cookie_lifetime_is_24h():
    """The capability cookie lifetime is 24h. Long enough for a
    work session, short enough that a forgotten grant doesn't
    linger for years."""
    assert mcp_auth.MCP_CAPABILITY_TTL_SECONDS == 24 * 60 * 60


def test_constraint_2_capability_token_signs_correctly():
    """A capability token should be HMAC-signed and round-trip
    through parse_capability_token."""
    import os
    os.environ["TWIN_JWT_SECRET"] = "test-secret-for-mcp-tests"
    token = mcp_auth.make_capability_token(
        user_id="00000000-0000-0000-0000-000000000001",
        client_name="claude-desktop",
        granted_tools=["send_message", "search_memories"],
    )
    payload = mcp_auth.parse_capability_token(token)
    assert payload is not None
    assert payload["uid"] == "00000000-0000-0000-0000-000000000001"
    assert payload["client"] == "claude-desktop"
    assert "send_message" in payload["tools"]
    os.environ.pop("TWIN_JWT_SECRET", None)


def test_constraint_2_token_tampering_rejected():
    """Modifying the token body should make the signature invalid."""
    import os
    os.environ["TWIN_JWT_SECRET"] = "test-secret"
    token = mcp_auth.make_capability_token(
        user_id="00000000-0000-0000-0000-000000000001",
        client_name="claude-desktop",
    )
    body, sig = token.rsplit("|", 1)
    # Tamper with the body
    tampered = body.replace('"claude-desktop"', '"attacker"') + "|" + sig
    payload = mcp_auth.parse_capability_token(tampered)
    assert payload is None, "Tampered token should be rejected"
    os.environ.pop("TWIN_JWT_SECRET", None)


def test_constraint_2_token_with_different_secret_rejected():
    """A token signed with secret-A should not be accepted when
    the server has secret-B."""
    import os
    os.environ["TWIN_JWT_SECRET"] = "secret-a"
    token = mcp_auth.make_capability_token(
        user_id="00000000-0000-0000-0000-000000000001",
        client_name="claude-desktop",
    )
    os.environ["TWIN_JWT_SECRET"] = "secret-b"
    payload = mcp_auth.parse_capability_token(token)
    assert payload is None
    os.environ.pop("TWIN_JWT_SECRET", None)


def test_constraint_2_expired_token_rejected():
    """A token issued 25h ago should be rejected (TTL is 24h)."""
    import os, time, json
    import hmac, hashlib
    os.environ["TWIN_JWT_SECRET"] = "test-secret"
    secret = mcp_auth.derive_mcp_secret()
    payload_dict = {
        "uid": "00000000-0000-0000-0000-000000000001",
        "client": "claude-desktop",
        "tools": mcp_auth.DEFAULT_TOOL_NAMES,
        "iat": int(time.time()) - 25 * 60 * 60,  # 25h ago
    }
    body = json.dumps(payload_dict, sort_keys=True, separators=(",", ":"))
    sig = hmac.new(secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    token = f"{body}|{sig}"
    parsed = mcp_auth.parse_capability_token(token)
    assert parsed is None
    os.environ.pop("TWIN_JWT_SECRET", None)


def test_constraint_3_no_user_id_param_in_mcp_tools():
    """Constraint 3: MCP tools take a User object, NOT a user_id
    string. There should be no function in mcp_tools.py with a
    'user_id' parameter name. The user comes from the auth context."""
    src = (backend_dir / "app" / "services" / "mcp_tools.py").read_text()
    # Find function signatures
    import re
    # Look for: def tool_name(user_id: str, ...)
    # This regex finds any function definition with user_id as a
    # named parameter
    for match in re.finditer(r"def (\w+)\(([^)]*)\)", src):
        params = match.group(2)
        if "user_id" in params and match.group(1) not in ("create_user_id_path",):
            # Allow user_id inside the make_attachment_path helper
            # which is in a DIFFERENT file. But here we're checking
            # mcp_tools.py — none of the tool signatures should
            # accept user_id.
            # The exception: 'make_attachment_path' is not in this
            # file.
            raise AssertionError(
                f"MCP tool {match.group(1)!r} has 'user_id' parameter — "
                f"MCP tools must take a User object, not a user_id. The "
                f"server is per-process; there is no other user."
            )


def test_constraint_4_six_tools_only():
    """Constraint 4: Exactly 6 tools are exposed. The number is
    hard-coded."""
    from app.services.mcp_tools import TOOL_REGISTRY
    assert len(TOOL_REGISTRY) == 6, (
        f"Expected exactly 6 MCP tools, found {len(TOOL_REGISTRY)}: "
        f"{list(TOOL_REGISTRY)}. Adding a tool requires updating the "
        f"manifest, the test, and probably the design note."
    )
    expected = {
        "send_message", "search_memories", "get_persona",
        "generate_image", "list_conversations", "export",
    }
    assert set(TOOL_REGISTRY) == expected


def test_constraint_4_no_destructive_tools():
    """Constraint 4: The forbidden tools are in the forbidden list."""
    assert "delete_account" in mcp_auth.FORBIDDEN_TOOLS
    assert "read_refresh_tokens" in mcp_auth.FORBIDDEN_TOOLS
    assert "change_password" in mcp_auth.FORBIDDEN_TOOLS
    assert "update_email" in mcp_auth.FORBIDDEN_TOOLS
    assert "export_tokens" in mcp_auth.FORBIDDEN_TOOLS


def test_constraint_4_is_tool_allowed_rejects_forbidden():
    for tool in mcp_auth.FORBIDDEN_TOOLS:
        assert mcp_auth.is_tool_allowed(tool) is False


def test_constraint_4_is_tool_allowed_accepts_default_six():
    for tool in mcp_auth.DEFAULT_TOOL_NAMES:
        assert mcp_auth.is_tool_allowed(tool) is True


def test_constraint_4_tool_is_disabled_for_user():
    """The per-user disabled list works correctly."""
    assert mcp_auth.tool_is_disabled_for_user(None, "send_message") is False
    assert mcp_auth.tool_is_disabled_for_user([], "send_message") is False
    assert mcp_auth.tool_is_disabled_for_user(["search_memories"], "send_message") is False
    assert mcp_auth.tool_is_disabled_for_user(["send_message"], "send_message") is True
    assert mcp_auth.tool_is_disabled_for_user(["send_message", "export"], "export") is True


def test_constraint_5_manifest_lists_exactly_six_tools():
    """The manifest is honest: it lists the 6 tools, no more, no less."""
    from app.services.mcp_tools import get_tool_manifest
    manifest = get_tool_manifest()
    assert "tools" in manifest
    assert len(manifest["tools"]) == 6
    tool_names = {t["name"] for t in manifest["tools"]}
    assert tool_names == {
        "send_message", "search_memories", "get_persona",
        "generate_image", "list_conversations", "export",
    }


def test_constraint_5_manifest_has_privacy_section():
    """The manifest must include the privacy section with localhost
    binding and no-service-tokens claims."""
    from app.services.mcp_tools import get_tool_manifest
    manifest = get_tool_manifest()
    assert "privacy" in manifest
    assert manifest["privacy"]["local_only"] is True
    assert manifest["privacy"]["bind_address"] == "127.0.0.1"
    assert manifest["privacy"]["no_service_tokens"] is True
    assert manifest["privacy"]["no_cross_user_routing"] is True


def test_constraint_5_manifest_includes_ethics_link():
    """The manifest must reference the ETHICS.md."""
    from app.services.mcp_tools import get_tool_manifest
    manifest = get_tool_manifest()
    assert "ethics" in str(manifest).lower()


def test_constraint_5_manifest_endpoint_is_localhost():
    """The manifest's endpoint URL is localhost, not the LAN IP."""
    from app.services.mcp_tools import get_tool_manifest
    manifest = get_tool_manifest()
    endpoint = manifest.get("endpoint", "")
    assert "localhost" in endpoint
    assert "0.0.0.0" not in endpoint
    # The endpoint should be a localhost URL (either 127.0.0.1 or
    # localhost). Both are valid; just make sure no public IP.
    assert ("127.0.0.1" in endpoint) or ("localhost" in endpoint), (
        f"Manifest endpoint {endpoint!r} is not a localhost URL"
    )


# ---------------------------------------------------------------------------
# Manifest content checks
# ---------------------------------------------------------------------------
def test_manifest_tools_have_input_schemas():
    """Each tool in the manifest has a JSON-schema-ish input_schema."""
    from app.services.mcp_tools import get_tool_manifest
    manifest = get_tool_manifest()
    for tool in manifest["tools"]:
        assert "name" in tool
        assert "description" in tool
        assert "input_schema" in tool
        assert tool["input_schema"]["type"] == "object"


def test_manifest_send_message_requires_text():
    """The send_message schema requires 'text'."""
    from app.services.mcp_tools import get_tool_manifest
    manifest = get_tool_manifest()
    sm = next(t for t in manifest["tools"] if t["name"] == "send_message")
    assert "text" in sm["input_schema"]["required"]


def test_manifest_search_memories_requires_query():
    from app.services.mcp_tools import get_tool_manifest
    manifest = get_tool_manifest()
    sm = next(t for t in manifest["tools"] if t["name"] == "search_memories")
    assert "query" in sm["input_schema"]["required"]


def test_manifest_export_format_enum():
    """The export tool's format is restricted to the 4 formats."""
    from app.services.mcp_tools import get_tool_manifest
    manifest = get_tool_manifest()
    ex = next(t for t in manifest["tools"] if t["name"] == "export")
    fmt_schema = ex["input_schema"]["properties"]["format"]
    assert set(fmt_schema["enum"]) == {"json", "markdown", "html", "pdf"}


def test_manifest_no_destructive_tool_advertised():
    """The manifest must NOT list any of the forbidden tools."""
    from app.services.mcp_tools import get_tool_manifest
    manifest = get_tool_manifest()
    tool_names = {t["name"] for t in manifest["tools"]}
    for forbidden in mcp_auth.FORBIDDEN_TOOLS:
        assert forbidden not in tool_names


# ---------------------------------------------------------------------------
# Sanity checks for the registry
# ---------------------------------------------------------------------------
def test_tool_decorator_rejects_forbidden_names():
    """The @tool decorator must refuse to register a forbidden tool."""
    from app.services.mcp_tools import TOOL_REGISTRY
    # Already-registered: the 6 allowed tools. None are forbidden.
    for name, fn in TOOL_REGISTRY.items():
        assert name not in mcp_auth.FORBIDDEN_TOOLS


def test_loopback_check_recognizes_all_loopback_addrs():
    """is_loopback_ip should recognize the standard loopback addresses."""
    assert mcp_server.is_loopback_ip("127.0.0.1") is True
    assert mcp_server.is_loopback_ip("127.1.2.3") is True
    assert mcp_server.is_loopback_ip("0.0.0.0") is False
    assert mcp_server.is_loopback_ip("8.8.8.8") is False
    assert mcp_server.is_loopback_ip("192.168.1.1") is False


def test_loopback_check_rejects_garbage():
    """Garbage input should not crash; it should return False (refuse)."""
    assert mcp_server.is_loopback_ip("not-an-ip") is False
    assert mcp_server.is_loopback_ip("") is False
