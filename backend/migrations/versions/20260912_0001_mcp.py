"""mcp — v3.5.0 MCP server + A2A capability manifest

Revision ID: 20260912_0001
Revises: 20260911_0001
Create Date: 2026-09-12 12:00:00.000000

Adds the v3.5.0 MCP server. The server runs in the user's
local backend process and exposes 6 tools over a localhost-only
HTTP endpoint. The capability is gated by the user's existing
auth (HttpOnly cookie) — no service tokens.

New column on `twins`:
- mcp_disabled_tools JSONB NOT NULL DEFAULT '[]'
  Per-user list of tool names the user has disabled. The MCP
  server returns 'tool disabled' for any disabled tool.

Backfill: not applicable. Existing twins get an empty list.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260912_0001"
down_revision: Union[str, None] = "20260911_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE twins
        ADD COLUMN IF NOT EXISTS mcp_disabled_tools JSONB NOT NULL DEFAULT '[]'::jsonb
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS mcp_disabled_tools")
