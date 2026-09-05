"""initial schema — users, twins, conversations, turns, memories, voice_profiles, refresh_tokens

Revision ID: 20260905_0001
Revises:
Create Date: 2026-09-05 00:01:00.000000

This is the first Alembic migration. It captures the full schema that the
project had under the v0.5.x `init_db()` runtime schema-creator. Existing
deployments that already have the schema will see this as a no-op because
the tables and columns already exist (we guard with IF NOT EXISTS where
possible and check for column existence before ALTER).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


# revision identifiers, used by Alembic.
revision: str = "20260905_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Enable pgvector (idempotent)
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # ── users ──
    op.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id UUID PRIMARY KEY,
            email VARCHAR(255) UNIQUE,
            password_hash VARCHAR(255),
            name VARCHAR(100),
            telegram_id BIGINT UNIQUE,
            telegram_username VARCHAR(255),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            last_active_at TIMESTAMP WITH TIME ZONE,
            last_login_at TIMESTAMP WITH TIME ZONE,
            onboarding_completed BOOLEAN NOT NULL DEFAULT FALSE,
            onboarding_step VARCHAR(50),
            questionnaire_answers JSONB,
            tier VARCHAR(20) NOT NULL DEFAULT 'free',
            messages_this_month INTEGER NOT NULL DEFAULT 0,
            messages_reset_at TIMESTAMP WITH TIME ZONE
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_users_email ON users (email)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_users_telegram_id ON users (telegram_id)")

    # ── twins ──
    op.execute("""
        CREATE TABLE IF NOT EXISTS twins (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(50) NOT NULL,
            persona_summary TEXT,
            persona_traits JSONB,
            default_voice_id VARCHAR(100),
            current_voice_id VARCHAR(100),
            current_voice_name VARCHAR(100),
            total_messages INTEGER NOT NULL DEFAULT 0,
            memory_count INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL
        )
    """)
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_twins_user_id ON twins (user_id)")

    # ── conversations ──
    op.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            started_at TIMESTAMP WITH TIME ZONE NOT NULL,
            ended_at TIMESTAMP WITH TIME ZONE,
            message_count INTEGER NOT NULL DEFAULT 0,
            topic_summary TEXT,
            user_rating INTEGER
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_conversations_user_id ON conversations (user_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_conversations_started_at ON conversations (started_at)")

    # ── turns ──
    op.execute("""
        CREATE TABLE IF NOT EXISTS turns (
            id UUID PRIMARY KEY,
            conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            user_text TEXT NOT NULL,
            twin_text TEXT NOT NULL,
            user_audio_duration_s FLOAT,
            twin_voice_id VARCHAR(100),
            user_rating INTEGER,
            user_feedback TEXT,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            memories_used JSONB NOT NULL DEFAULT '[]'::jsonb,
            embedding vector(1024)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_turns_conversation_id ON turns (conversation_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_turns_created_at ON turns (created_at)")

    # ── memories ──
    op.execute("""
        CREATE TABLE IF NOT EXISTS memories (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            content TEXT NOT NULL,
            category VARCHAR(50) NOT NULL,
            confidence FLOAT NOT NULL DEFAULT 1.0,
            source_type VARCHAR(50) NOT NULL DEFAULT 'extracted',
            source_turn_id UUID REFERENCES turns(id) ON DELETE SET NULL,
            is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
            is_deleted BOOLEAN NOT NULL DEFAULT FALSE,
            access_count INTEGER NOT NULL DEFAULT 0,
            last_accessed_at TIMESTAMP WITH TIME ZONE,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
            embedding vector(1024)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_memories_user_id ON memories (user_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_memories_category ON memories (category)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_memories_is_deleted ON memories (is_deleted)")

    # ── voice_profiles ──
    op.execute("""
        CREATE TABLE IF NOT EXISTS voice_profiles (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(50) NOT NULL,
            voice_id VARCHAR(100) NOT NULL,
            voice_name VARCHAR(100) NOT NULL,
            speed FLOAT NOT NULL DEFAULT 1.0,
            pitch INTEGER NOT NULL DEFAULT 0,
            is_default BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_voice_profiles_user_id ON voice_profiles (user_id)")

    # ── refresh_tokens ──
    op.execute("""
        CREATE TABLE IF NOT EXISTS refresh_tokens (
            id UUID PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash VARCHAR(255) NOT NULL UNIQUE,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            revoked_at TIMESTAMP WITH TIME ZONE,
            user_agent VARCHAR(500),
            ip_address VARCHAR(45)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_refresh_tokens_user_id ON refresh_tokens (user_id)")


def downgrade() -> None:
    # Drop in reverse order of FK dependencies
    op.execute("DROP TABLE IF EXISTS refresh_tokens")
    op.execute("DROP TABLE IF EXISTS voice_profiles")
    op.execute("DROP TABLE IF EXISTS memories")
    op.execute("DROP TABLE IF EXISTS turns")
    op.execute("DROP TABLE IF EXISTS conversations")
    op.execute("DROP TABLE IF EXISTS twins")
    op.execute("DROP TABLE IF EXISTS users")
    # Note: we don't drop the vector extension — other DBs may use it
