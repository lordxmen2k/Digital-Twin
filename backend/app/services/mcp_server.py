"""MCP server (v3.5.0).

The MCP server runs in the same process as the FastAPI
backend, but it can be bound to a different port (e.g. 8765)
and it accepts only localhost connections. The bind
address is hard-enforced.

Hard rules (enforced + tested in test_mcp.py):
1. Default bind address is 127.0.0.1, port 8765.
2. If MCP_HOST is set to anything other than '127.0.0.1',
   '::1', or 'localhost', the server REFUSES TO START.
3. The server refuses to accept connections on a non-loopback
   address (verified at startup).
4. No `MCP_API_KEY` env var is read.
"""
from __future__ import annotations

import os
import socket
from typing import Final


# The default bind address. NEVER change this default to a
# non-loopback address. Override only via the MCP_HOST env var
# (which is checked against the allowlist in `validate_host`).
DEFAULT_MCP_HOST: Final[str] = "127.0.0.1"
DEFAULT_MCP_PORT: Final[int] = 8765

# The allowlist of bind addresses. Anything not in this list
# causes the server to refuse to start.
ALLOWED_HOSTS: Final[frozenset[str]] = frozenset({
    "127.0.0.1",
    "::1",
    "localhost",
})


def validate_host(host: str) -> tuple[bool, str]:
    """Return (ok, reason). If ok is False, the server must
    refuse to start with the given host."""
    if host not in ALLOWED_HOSTS:
        return False, (
            f"MCP_HOST={host!r} is not in the allowlist. The MCP server "
            f"binds to localhost ONLY. Allowed hosts: {sorted(ALLOWED_HOSTS)}. "
            f"If you really need to bind to a different address (you don't), "
            f"edit ALLOWED_HOSTS in app/services/mcp_server.py — and explain "
            f"in your commit message why."
        )
    return True, ""


def get_mcp_config() -> dict[str, str | int]:
    """Read the MCP server config from env. Validates the host
    and raises if it's not in the allowlist."""
    host = os.environ.get("MCP_HOST", DEFAULT_MCP_HOST)
    port = int(os.environ.get("MCP_PORT", str(DEFAULT_MCP_PORT)))
    ok, reason = validate_host(host)
    if not ok:
        raise ValueError(reason)
    return {"host": host, "port": port}


def is_loopback_ip(ip: str) -> bool:
    """True if the IP is a loopback address. Used at startup
    to verify the bind succeeded on a loopback interface."""
    try:
        addr = ipaddress.ip_address(ip)
        return addr.is_loopback
    except ValueError:
        # Try DNS resolution
        try:
            infos = socket.getaddrinfo(ip, None)
            return all(socket.inet_aton(info[4][0]) == socket.inet_aton("127.0.0.1") for info in infos if info[0] == socket.AF_INET)
        except (socket.gaierror, OSError):
            return False


import ipaddress  # noqa: E402  (kept after the helper that uses it)


def startup_self_check(bound_host: str, bound_port: int) -> tuple[bool, str]:
    """Verify that the server is actually bound to a loopback
    address. Called right after `bind()` succeeds.

    Returns (ok, message). If ok is False, the server should
    shut itself down."""
    if not is_loopback_ip(bound_host):
        return False, (
            f"MCP server bound to {bound_host}:{bound_port} which is NOT a "
            f"loopback address. Refusing to start. This is a hard security "
            f"check (see app/services/mcp_server.py)."
        )
    return True, f"MCP server bound to {bound_host}:{bound_port} (loopback, OK)"


# The startup log message. Goes to stderr so it shows in
# the user's terminal but never gets confused with the
# normal app log.
STARTUP_BANNER: Final[str] = (
    "╭───────────────────────────────────────────────╮\n"
    "│  MCP server starting (v3.5.0)                  │\n"
    "│  Localhost only. No service tokens.            │\n"
    "│  6 tools, all require user grant.              │\n"
    "╰───────────────────────────────────────────────╯"
)
