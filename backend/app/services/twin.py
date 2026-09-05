"""Main twin orchestrator: ties together persona, memory, LLM, TTS, ASR, search.

This is the core brain of the product. When the user sends a voice message:

1. Transcribe the audio (faster-whisper)
2. Optionally run web search if the message looks like a current-events question
3. Recall relevant memories
4. Build the LLM context: system prompt + memories + search results + history
5. Generate the twin's text reply
6. Synthesize the reply to audio (MiniMax TTS with F0 matching)
7. Return the audio bytes + text
8. Async: extract new memories from the turn, persist
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import Conversation, Turn, Twin, User
from app.services.llm import OllamaClient
from app.services.memory import MemoryService
from app.services.persona import PersonaService
from app.services.search import SearchService
from app.services.voice_out import TTSService

logger = structlog.get_logger(__name__)


# Heuristics to detect "needs web search" messages
SEARCH_TRIGGERS = [
    r"\b(weather|forecast)\b",
    r"\b(news|today|this week|yesterday|latest)\b",
    r"\b(price|stock|crypto|score|game)\b",
    r"\b(when does|when is|when will)\b",
    r"\b(what is|what's|who is|who's|where is|where's)\b",
    r"\b(search|google|look up|find out)\b",
]


@dataclass
class TwinReply:
    text: str
    audio: bytes
    conversation_id: uuid.UUID
    turn_id: uuid.UUID
    memories_used: list[str]
    web_search_used: bool


class TwinService:
    """The main orchestrator. Owns the conversation flow end-to-end."""

    def __init__(
        self,
        llm: OllamaClient,
        tts: TTSService,
        memory: MemoryService,
        persona: PersonaService,
        search: SearchService,
    ):
        self.llm = llm
        self.tts = tts
        self.memory = memory
        self.persona = persona
        self.search = search
        self.settings = get_settings()

    async def get_or_create_conversation(
        self, db: AsyncSession, user: User
    ) -> Conversation:
        """Get the active conversation or start a new one.

        Strategy: keep one "active" conversation that we keep appending to
        until the user explicitly starts a new one with /chat.
        """
        # Find the most recent non-ended conversation
        stmt = (
            select(Conversation)
            .where(Conversation.user_id == user.id, Conversation.ended_at.is_(None))
            .order_by(Conversation.started_at.desc())
            .limit(1)
        )
        result = await db.execute(stmt)
        conv = result.scalar_one_or_none()
        if conv:
            return conv
        # Else create new
        conv = Conversation(user_id=user.id)
        db.add(conv)
        await db.commit()
        await db.refresh(conv)
        return conv

    async def start_new_conversation(
        self, db: AsyncSession, user: User
    ) -> Conversation:
        """Force a new conversation. Called by /chat command."""
        # End any active conversation
        await db.execute(
            Conversation.__table__.update()
            .where(Conversation.user_id == user.id, Conversation.ended_at.is_(None))
            .values(ended_at=datetime.now(timezone.utc))
        )
        conv = Conversation(user_id=user.id)
        db.add(conv)
        await db.commit()
        await db.refresh(conv)
        return conv

    async def process_turn(
        self,
        db: AsyncSession,
        user: User,
        user_text: str,
        user_audio_duration_s: float | None = None,
        is_voice: bool = True,
    ) -> TwinReply:
        """The main entry point. Process one user message and return a reply."""
        # Get twin
        twin_stmt = select(Twin).where(Twin.user_id == user.id)
        twin = (await db.execute(twin_stmt)).scalar_one_or_none()
        if not twin:
            raise ValueError("User has no twin; complete onboarding first")

        # Get or create conversation
        conversation = await self.get_or_create_conversation(db, user)

        # Build context
        system_prompt = twin.persona_prompt or "You are a friendly AI companion."

        # Recall relevant memories
        memory_context = await self.memory.get_relevant_context(db, user.id, user_text)

        # Web search if needed
        search_context = ""
        web_search_used = False
        if self._needs_search(user_text):
            search_context = await self.search.search_summary(user_text, max_results=3)
            web_search_used = bool(search_context)

        # Build full system prompt with context
        full_system = system_prompt
        if memory_context:
            full_system += f"\n\n{memory_context}"
        if search_context:
            full_system += f"\n\n{search_context}"

        # Build message history (last N turns)
        history = await self._get_history(db, conversation)

        messages = []
        for turn in history:
            messages.append({"role": "user", "content": turn.user_text})
            messages.append({"role": "assistant", "content": turn.twin_text})
        messages.append({"role": "user", "content": user_text})

        # Generate reply
        logger.info(
            "twin_generating",
            user_id=str(user.id),
            n_history=len(history),
            has_memories=bool(memory_context),
            has_search=web_search_used,
        )
        twin_text = await self.llm.chat(
            messages=messages,
            system=full_system,
            temperature=0.8,  # Conversational, a bit of variety
            max_tokens=200,  # Voice messages should be concise
        )

        # Synthesize to audio
        audio = await self.tts.synthesize(
            text=twin_text,
            voice_id=twin.current_voice_id,
        )

        # Persist the turn
        turn = Turn(
            conversation_id=conversation.id,
            user_id=user.id,
            user_text=user_text,
            user_audio_duration_s=user_audio_duration_s,
            user_audio_was_voice=is_voice,
            twin_text=twin_text,
            twin_voice_id=twin.current_voice_id,
        )
        db.add(turn)
        await db.flush()  # Get the turn.id for memory references

        # Embed the turn for semantic search
        turn.embedding = await self.llm.embed(f"User: {user_text}\nTwin: {twin_text}")

        # Update conversation
        conversation.message_count += 1
        conversation.transcript = (conversation.transcript or []) + [
            {
                "user": user_text,
                "twin": twin_text,
                "at": datetime.now(timezone.utc).isoformat(),
            }
        ]

        # Update twin stats
        twin.total_messages += 1

        await db.commit()
        await db.refresh(turn)

        # Async-extract memories (don't block the reply on this)
        await self._extract_and_store_memories(db, user, turn, twin_text)

        # Build memory reference list (for logging)
        memory_ids = [str(m.id) for m, _ in await self.memory.recall(db, user.id, user_text)]

        return TwinReply(
            text=twin_text,
            audio=audio,
            conversation_id=conversation.id,
            turn_id=turn.id,
            memories_used=memory_ids,
            web_search_used=web_search_used,
        )

    async def _extract_and_store_memories(
        self,
        db: AsyncSession,
        user: User,
        turn: Turn,
        twin_text: str,
    ) -> None:
        """Run the LLM-based memory extraction for this turn."""
        try:
            memories = await self.persona.extract_memories_from_turn(
                db=db,
                user_id=user.id,
                user_text=turn.user_text,
                twin_text=twin_text,
            )
            if memories:
                for m in memories:
                    m["source_type"] = "conversation"
                await self.memory.add_batch(
                    db=db,
                    user_id=user.id,
                    memories=memories,
                    source_turn_id=turn.id,
                )
                logger.info(
                    "memories_extracted",
                    user_id=str(user.id),
                    turn_id=str(turn.id),
                    n=len(memories),
                )
        except Exception as e:
            logger.warning("memory_extraction_failed", error=str(e), turn_id=str(turn.id))

    async def _get_history(
        self, db: AsyncSession, conversation: Conversation, max_turns: int | None = None
    ) -> list[Turn]:
        """Get the last N turns of the conversation for context."""
        max_turns = max_turns or self.settings.conversation_history_max_turns
        stmt = (
            select(Turn)
            .where(Turn.conversation_id == conversation.id)
            .order_by(Turn.created_at.desc())
            .limit(max_turns)
        )
        result = await db.execute(stmt)
        turns = list(result.scalars().all())
        return list(reversed(turns))  # Chronological order

    def _needs_search(self, text: str) -> bool:
        """Quick heuristic: does this message need web search?"""
        text_lower = text.lower()
        return any(re.search(pattern, text_lower) for pattern in SEARCH_TRIGGERS)

    async def rate_turn(
        self,
        db: AsyncSession,
        user: User,
        turn_id: uuid.UUID,
        rating: int,
        feedback: str | None = None,
    ) -> bool:
        """User rates a turn. Triggers persona update on negative feedback."""
        if not 1 <= rating <= 5:
            raise ValueError("Rating must be 1-5")

        stmt = select(Turn).where(Turn.id == turn_id, Turn.user_id == user.id)
        turn = (await db.execute(stmt)).scalar_one_or_none()
        if not turn:
            return False

        turn.user_rating = rating
        turn.user_feedback = feedback

        # Update twin's average rating
        twin_stmt = select(Twin).where(Twin.user_id == user.id)
        twin = (await db.execute(twin_stmt)).scalar_one()
        if twin.avg_user_rating is None:
            twin.avg_user_rating = float(rating)
        else:
            # Exponential moving average, weight 0.1
            twin.avg_user_rating = 0.9 * twin.avg_user_rating + 0.1 * rating

        await db.commit()

        # If negative rating + feedback, update persona
        if rating <= 2 and feedback:
            await self.persona.update_persona_from_feedback(
                db=db, twin=twin, user_text=turn.user_text, twin_text=turn.twin_text, feedback=feedback
            )
        return True
