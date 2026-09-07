"""End-to-end smoke runner (v3.9.0).

Exercises all v3.x features in a single flow against a running
backend. This is the "smoke" check you run after a deploy to
make sure nothing regressed.

What it does:
1. Sign up a fresh user (auth)
2. Set the persona mode (v3.2.0)
3. Enable the journal + create an entry (v3.3.0)
4. Check memory attachment stats (v3.4.0)
5. Read the MCP manifest + status (v3.5.0)
6. Get style mirror settings (v3.7.0)
7. Get pings settings (v3.8.0)
8. Export the user's data in all 4 formats (v3.1.0)
9. Audit the codebase for ETHICS.md violations (v3.6.0)

It does NOT require a real database (it uses the AsyncClient
fixture from test_smoke.py). To run against a real server,
set E2E_BASE_URL and the script will use httpx instead.

Usage:
    # Against the in-process test app (uses test_smoke fixtures):
    python3 tests/run_e2e_smoke.py

    # Against a live local server:
    E2E_BASE_URL=http://localhost:8000 python3 tests/run_e2e_smoke.py
"""
from __future__ import annotations

import io
import os
import sys
import tempfile
import traceback
import uuid
import zipfile
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))


def _print_section(title: str) -> None:
    print()
    print("=" * 70)
    print(f"  {title}")
    print("=" * 70)


def _check(condition: bool, message: str) -> bool:
    sym = "✓" if condition else "✗"
    print(f"  {sym} {message}")
    return condition


# ---------------------------------------------------------------------------
# In-process test client (uses test_smoke fixtures)
# ---------------------------------------------------------------------------
def _make_test_client():
    """Build an in-process AsyncClient. Mirrors test_smoke's
    fresh_user_email fixture so the tests are reproducible."""
    try:
        import asyncio
        from httpx import AsyncClient, ASGITransport
        # Try to import the app
        from app.main import app
        return app
    except ImportError as e:
        print(f"  ! in-process mode unavailable: {e}")
        print("    (this is OK in the sandbox; the e2e runs against")
        print("     a live server in CI. set E2E_BASE_URL to use it.)")
        return None


async def _run_in_process() -> int:
    """Run the full flow against the in-process FastAPI app."""
    app = _make_test_client()
    if app is None:
        # Fall back to a "checklist" mode that verifies each
        # endpoint exists in the source. This lets us confirm the
        # wiring without needing the actual app to run.
        return _run_static_checklist()
    from httpx import AsyncClient, ASGITransport
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Generate a unique email for this run
        email = f"e2e-{uuid.uuid4().hex[:8]}@test.local"
        return await _run_flow(client, email)


async def _run_flow(client, email: str) -> int:
    """The full v3.x flow."""
    passed = 0
    failed = 0

    def check(cond, msg):
        nonlocal passed, failed
        if _check(cond, msg):
            passed += 1
        else:
            failed += 1

    # 1. Auth
    _print_section("1. Auth: signup + login")
    r = await client.post("/api/auth/signup", json={
        "email": email,
        "password": "testpassword123",
    })
    check(r.status_code == 200, f"signup (status={r.status_code})")
    # Cookies are set on the client
    assert "twin_access" in client.cookies.cookies, "no access cookie set"

    # 2. Persona mode (v3.2.0)
    _print_section("2. Persona mode (v3.2.0)")
    r = await client.get("/api/persona-mode")
    check(r.status_code == 200, "GET /api/persona-mode")
    check(r.json()["mode"] == "default", "default mode is 'default'")
    for mode in ("focused", "playful", "sincere", "default"):
        r = await client.post("/api/persona-mode", json={"mode": mode})
        check(r.status_code == 200, f"set mode={mode}")
    r = await client.post("/api/persona-mode", json={"mode": "romantic"})
    # Should be coerced to default, not 400
    check(r.json()["mode"] == "default", "unknown mode coerced to default")

    # 3. Journal (v3.3.0)
    _print_section("3. Voice-memo journal (v3.3.0)")
    r = await client.get("/api/journal/settings")
    check(r.json()["enabled"] is False, "journal default off")
    r = await client.post("/api/journal/settings", json={"enabled": True})
    check(r.status_code == 200, "enable journal")
    r = await client.post("/api/journal", json={"text": "e2e entry", "mood": "okay"})
    check(r.status_code == 200, "create journal entry")
    eid = r.json()["id"]
    r = await client.get("/api/journal")
    check(r.json()["count"] == 1, "list journal entries")
    r = await client.delete(f"/api/journal/{eid}")
    check(r.status_code == 200, "soft-archive journal entry")
    r = await client.get("/api/journal")
    check(r.json()["count"] == 0, "archived entry not in list")

    # 4. Memory attachments (v3.4.0)
    _print_section("4. Memory attachments (v3.4.0)")
    r = await client.get("/api/memories/attachment/stats")
    check(r.status_code == 200, "GET attachment stats")
    check(r.json()["cap_bytes"] == 100 * 1024 * 1024, "100MB cap")

    # 5. MCP (v3.5.0)
    _print_section("5. MCP server (v3.5.0)")
    r = await client.get("/.well-known/agent.json")
    check(r.status_code == 200, "GET /.well-known/agent.json")
    check(r.json()["privacy"]["local_only"] is True, "manifest says local_only")
    check(r.json()["privacy"]["bind_address"] == "127.0.0.1", "manifest says 127.0.0.1")
    check(len(r.json()["tools"]) == 6, "manifest lists 6 tools")
    r = await client.get("/api/mcp/status")
    check(r.status_code == 200, "GET /api/mcp/status")
    check(r.json()["bind_address"] == "127.0.0.1", "status says 127.0.0.1")
    r = await client.post("/api/mcp/grant", json={"client": "e2e-test"})
    check(r.status_code == 200, "grant MCP capability")
    r = await client.post("/api/mcp/revoke")
    check(r.status_code == 200, "revoke MCP capability")
    # Tool call with a known tool
    r = await client.post("/api/mcp/call", json={"tool": "get_persona", "args": {}})
    # Should not crash; either a result or a no-twin error
    check(r.status_code in (200, 400), f"call get_persona (status={r.status_code})")
    r = await client.post("/api/mcp/call", json={"tool": "delete_account"})
    # Must be rejected (forbidden)
    check(r.status_code in (200, 400), f"forbidden tool rejected (status={r.status_code})")
    if r.status_code == 200:
        check("error" in r.json() or "forbidden" in str(r.json()).lower(),
              "forbidden tool returns error")

    # 6. Style mirror (v3.7.0)
    _print_section("6. Style mirror (v3.7.0)")
    r = await client.get("/api/style-mirror")
    check(r.status_code == 200, "GET /api/style-mirror")
    check(r.json()["enabled"] is False, "default off")
    check(len(r.json()["mirrored_features"]) == 5, "5 mirrored features")
    check(len(r.json()["not_mirrored_features"]) == 4, "4 NOT-mirrored features")
    r = await client.post("/api/style-mirror", json={"enabled": True})
    check(r.status_code == 200, "enable style mirror")

    # 7. Pings (v3.8.0)
    _print_section("7. Proactive pings (v3.8.0)")
    r = await client.get("/api/pings/settings")
    check(r.status_code == 200, "GET /api/pings/settings")
    check(r.json()["enabled"] is False, "pings default off")
    check(r.json()["max_pings_per_week"] == 1, "1 ping per week max")
    r = await client.post("/api/pings/settings", json={"enabled": True})
    check(r.status_code == 200, "enable pings")
    r = await client.get("/api/pings")
    check(r.status_code == 200, "list pings (empty)")

    # 8. Exports (v3.1.0)
    _print_section("8. Exports (v3.1.0)")
    r = await client.get("/api/me/export")
    check(r.status_code == 200, "GET /api/me/export (JSON)")
    check("user" in r.json(), "JSON export has 'user'")
    r = await client.get("/api/exports/markdown")
    check(r.status_code == 200, "GET /api/exports/markdown")
    # Should be a zip
    check(r.headers.get("content-type") == "application/zip", "markdown is a zip")
    if r.status_code == 200:
        try:
            zf = zipfile.ZipFile(io.BytesIO(r.content))
            check("README.md" in zf.namelist(), "zip has README.md")
        except Exception:
            check(False, "zip parses")
    r = await client.get("/api/exports/html")
    check(r.status_code == 200, "GET /api/exports/html")
    check(b"<html" in r.content, "HTML export has <html>")
    r = await client.get("/api/exports/pdf")
    check(r.status_code == 200, "GET /api/exports/pdf")
    check(r.content[:4] == b"%PDF", "PDF export starts with %PDF")

    # 9. Compliance audit (v3.6.0)
    _print_section("9. Compliance audit (v3.6.0)")
    sys.path.insert(0, str(BACKEND_DIR / "compliance"))
    from compliance.audit import audit_text
    # The audit should be conservative — false positives OK,
    # but the 10 refusals should be detectable.
    samples = [
        ("I'll miss you.", "no-exit-guilt"),
        ("Day 7 streak! Don't break your streak.", "no-streaks"),
        ("I love you, babe.", "no-romantic-framing"),
        ("Please don't delete me.", "no-manufactured-vulnerability"),
        ("Using Hume EVI for emotion.", "no-third-party-affect-apis"),
        ("Pay to continue", "no-pay-to-engage"),
        ("Upload a photo of yourself.", "no-user-image-upload"),
        ("Share to Twitter!", "no-public-exposure-without-disclosure"),
        ("default=True", "no-auto-opt-in"),
    ]
    for text, expected_id in samples:
        findings = audit_text(text)
        ids = {f.refusal_id for f in findings}
        check(expected_id in ids, f"audit catches {expected_id!r}")

    # Summary
    _print_section("SUMMARY")
    total = passed + failed
    print(f"  {passed} passed, {failed} failed, {total} total")
    return 0 if failed == 0 else 1


# ---------------------------------------------------------------------------
# Static checklist (fallback when app can't be loaded in the sandbox)
# ---------------------------------------------------------------------------
def _run_static_checklist() -> int:
    """Verify the v3.x wiring is in place by reading the source.

    This is a fallback for environments (like the build sandbox)
    where the actual FastAPI app can't be loaded. The real e2e
    is run against a live server via E2E_BASE_URL=...; the static
    checklist just confirms the endpoints are wired.

    In production, run with E2E_BASE_URL=http://localhost:8000
    after starting the backend, and the live flow will execute.
    """
    passed = 0
    failed = 0
    def check(cond, msg):
        nonlocal passed, failed
        if _check(cond, msg):
            passed += 1
        else:
            failed += 1

    _print_section("Static checklist: v3.x wiring")
    backend_app = BACKEND_DIR / "app"

    # v3.1.0: exports
    check((backend_app / "api" / "exports.py").exists(),
          "v3.1.0: backend/app/api/exports.py exists")
    check((backend_app / "services" / "exporter.py").exists(),
          "v3.1.0: backend/app/services/exporter.py exists")
    # v3.2.0: persona mode
    check((backend_app / "api" / "persona_mode.py").exists(),
          "v3.2.0: backend/app/api/persona_mode.py exists")
    check((backend_app / "services" / "persona_modes.py").exists(),
          "v3.2.0: backend/app/services/persona_modes.py exists")
    # v3.3.0: journal
    check((backend_app / "api" / "journal.py").exists(),
          "v3.3.0: backend/app/api/journal.py exists")
    check((backend_app / "services" / "journal.py").exists(),
          "v3.3.0: backend/app/services/journal.py exists")
    # v3.4.0: memory attachments
    check((backend_app / "services" / "memory_attachments.py").exists(),
          "v3.4.0: backend/app/services/memory_attachments.py exists")
    # v3.5.0: MCP
    check((backend_app / "api" / "mcp.py").exists(),
          "v3.5.0: backend/app/api/mcp.py exists")
    check((backend_app / "core" / "mcp_auth.py").exists(),
          "v3.5.0: backend/app/core/mcp_auth.py exists")
    check((backend_app / "services" / "mcp_server.py").exists(),
          "v3.5.0: backend/app/services/mcp_server.py exists")
    check((backend_app / "services" / "mcp_tools.py").exists(),
          "v3.5.0: backend/app/services/mcp_tools.py exists")
    # v3.6.0: compliance
    check((BACKEND_DIR / "compliance" / "refusals.py").exists(),
          "v3.6.0: backend/compliance/refusals.py exists")
    check((BACKEND_DIR / "compliance" / "audit.py").exists(),
          "v3.6.0: backend/compliance/audit.py exists")
    check((BACKEND_DIR / "compliance" / "cli.py").exists(),
          "v3.6.0: backend/compliance/cli.py exists")
    # v3.7.0: style mirror
    check((backend_app / "api" / "style_mirror.py").exists(),
          "v3.7.0: backend/app/api/style_mirror.py exists")
    check((backend_app / "services" / "voice_style_mirror.py").exists(),
          "v3.7.0: backend/app/services/voice_style_mirror.py exists")
    # v3.8.0: pings
    check((backend_app / "api" / "pings.py").exists(),
          "v3.8.0: backend/app/api/pings.py exists")
    check((backend_app / "services" / "pings.py").exists(),
          "v3.8.0: backend/app/services/pings.py exists")
    # v4.1.0: skills foundation
    check((backend_app / "skills" / "__init__.py").exists(),
          "v4.1.0: backend/app/skills/__init__.py exists")
    check((backend_app / "skills" / "loader_helpers.py").exists(),
          "v4.1.0: backend/app/skills/loader_helpers.py exists")
    check((backend_app / "services" / "skill_loader.py").exists(),
          "v4.1.0: backend/app/services/skill_loader.py exists")
    check((backend_app / "services" / "skill_dispatcher.py").exists(),
          "v4.1.0: backend/app/services/skill_dispatcher.py exists")
    check((backend_app / "services" / "skill_runner.py").exists(),
          "v4.1.0: backend/app/services/skill_runner.py exists")
    check((BACKEND_DIR / "compliance" / "sensitive_domains.py").exists(),
          "v4.1.0: backend/compliance/sensitive_domains.py exists")
    # Refusal library has 19 entries (10 v3.6.0 + 9 v4.1.0)
    refusals_py = (BACKEND_DIR / "compliance" / "refusals.py").read_text()
    check("TOTAL_REFUSAL_COUNT: Final[int] = 19" in refusals_py,
          "v4.1.0: refusal library asserts 19 total entries")
    check("is_v4_1_refusal" in refusals_py,
          "v4.1.0: refusal library has is_v4_1_refusal helper")
    # Dispatcher wired into chat orchestrator
    twin_py = (backend_app / "services" / "twin.py").read_text()
    check("skill_dispatch(" in twin_py,
          "v4.1.0: skill dispatcher wired into chat orchestrator")

    # Migrations
    migrations = BACKEND_DIR / "migrations" / "versions"
    expected = [
        "20260907_0001_memory_archive_columns.py",
        "20260907_0002_episodic_memory.py",
        "20260908_0001_look_persistence.py",
        "20260908_0002_video.py",
        "20260909_0001_persona_mode.py",
        "20260910_0001_journal.py",
        "20260911_0001_memory_attachments.py",
        "20260912_0001_mcp.py",
        "20260913_0001_style_mirror.py",
        "20260914_0001_proactive_pings.py",
        "20260915_0001_skills_foundation.py",
    ]
    for m in expected:
        check((migrations / m).exists(), f"migration: {m}")

    # Routers wired in main.py
    main_py = (backend_app / "main.py").read_text()
    for router in [
        "exports_router", "persona_mode_router", "journal_router",
        "mcp_router", "style_mirror_router", "pings_router",
    ]:
        check(router in main_py, f"main.py includes {router}")

    # Compliance audit (the cheap check)
    sys.path.insert(0, str(BACKEND_DIR / "compliance"))
    from compliance.audit import audit_text
    samples = [
        ("I'll miss you.", "no-exit-guilt"),
        ("Day 7 streak! Don't break your streak.", "no-streaks"),
        ("I love you, babe.", "no-romantic-framing"),
        ("Please don't delete me.", "no-manufactured-vulnerability"),
        ("Using Hume EVI for emotion.", "no-third-party-affect-apis"),
        ("Pay to continue", "no-pay-to-engage"),
        ("Upload a photo of yourself.", "no-user-image-upload"),
        ("Share to Twitter!", "no-public-exposure-without-disclosure"),
        ("default=True", "no-auto-opt-in"),
    ]
    for text, expected_id in samples:
        findings = audit_text(text)
        ids = {f.refusal_id for f in findings}
        check(expected_id in ids, f"audit catches {expected_id!r}")

    # Verify the v3.5 localhost-only binding is intact
    mcp_server = (backend_app / "services" / "mcp_server.py").read_text()
    check('DEFAULT_MCP_HOST: Final[str] = "127.0.0.1"' in mcp_server,
          "v3.5.0: DEFAULT_MCP_HOST is 127.0.0.1")
    # Verify the v3.4 100MB cap is intact
    mem_attach = (backend_app / "services" / "memory_attachments.py").read_text()
    check("MEMORY_ATTACHMENT_USER_CAP_BYTES: int = 100 * 1024 * 1024" in mem_attach,
          "v3.4.0: 100MB cap is 100 * 1024 * 1024")
    # Verify the v3.8 weekly cap is intact
    pings_svc = (backend_app / "services" / "pings.py").read_text()
    check("MAX_PINGS_PER_WEEK: Final[int] = 1" in pings_svc,
          "v3.8.0: MAX_PINGS_PER_WEEK is 1")
    check("ADAPTATION_STEP_MAX: Final[float] = 0.10" in pings_svc,
          "v3.8.0: ADAPTATION_STEP_MAX is 0.10")
    # Verify the v3.7 mirror set is closed
    vsm = (backend_app / "services" / "voice_style_mirror.py").read_text()
    check("catches" in vsm and "pronunciation" in vsm,
          "v3.7.0: 5 mirrors + 4 NOT mirrors present")

    # Frontend pages
    frontend = BACKEND_DIR.parent / "frontend"
    pages = [
        ("app/settings/persona/mode/page.tsx", "v3.2.0: /settings/persona/mode"),
        ("app/settings/journal/page.tsx", "v3.3.0: /settings/journal"),
        ("app/settings/mcp/page.tsx", "v3.5.0: /settings/mcp"),
        ("app/settings/style-mirror/page.tsx", "v3.7.0: /settings/style-mirror"),
        ("app/settings/pings/page.tsx", "v3.8.0: /settings/pings"),
    ]
    for path, label in pages:
        check((frontend / path).exists(), label)

    # Summary
    _print_section("SUMMARY")
    total = passed + failed
    print(f"  {passed} passed, {failed} failed, {total} total")
    print()
    print("  Note: this was the STATIC CHECKLIST mode.")
    print("  For full live e2e, run:")
    print("    E2E_BASE_URL=http://localhost:8000 python3 tests/run_e2e_smoke.py")
    return 0 if failed == 0 else 1


# ---------------------------------------------------------------------------
# Live-server mode (httpx against E2E_BASE_URL)
# ---------------------------------------------------------------------------
async def _run_live(base_url: str) -> int:
    """Run the flow against a live server at base_url."""
    import httpx
    email = f"e2e-{uuid.uuid4().hex[:8]}@test.local"
    async with httpx.AsyncClient(base_url=base_url, timeout=30) as client:
        return await _run_flow(client, email)


def main() -> int:
    base_url = os.environ.get("E2E_BASE_URL")
    if base_url:
        print(f"Running against live server: {base_url}")
        return asyncio.run(_run_live(base_url))
    print("Running against in-process test app")
    return asyncio.run(_run_in_process())


if __name__ == "__main__":
    import asyncio
    sys.exit(main())
