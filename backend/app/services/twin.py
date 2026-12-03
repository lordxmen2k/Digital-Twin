"""Main twin orchestrator: ties together persona, memory, LLM, TTS, ASR, search, image.

This is the core brain of the product. When the user sends a voice message:

1. Transcribe the audio (faster-whisper)
2. Optionally run web search if the message looks like a current-events question
3. Optionally analyze an attached image (MiniMax VLM)
4. Recall relevant memories
5. Build the LLM context: system prompt + memories + search results + history
6. Generate the twin's text reply
7. Optionally generate an image if the user asked for one (MiniMax image-01)
8. Synthesize the reply to audio (MiniMax TTS with F0 matching)
9. Return the audio bytes + text + optional generated image
10. Async: extract new memories from the turn, persist
"""
from __future__ import annotations

import asyncio
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import Conversation, GeneratedImage, Turn, Twin, User
from app.db.session import AsyncSessionLocal
from app.services.context_budget import trim_history_to_context
from app.services.gpu_arbiter import get_gpu_arbiter
from app.services.image_gen import ImageGenService, GeneratedImage as GenImgResult
from app.services.image_understand import ImageUnderstandService, ImageUnderstanding
from app.services.llm import ContextWindowExceeded, OllamaClient
from app.services.look import LookService, get_look_service
from app.services.memory import MemoryService
from app.services.persona import PersonaService
from app.services.search import SearchService
from app.services.tts import UnifiedTTS as TTSService  # backward-compat alias

logger = structlog.get_logger(__name__)


# ── v6.0.0: Image-safe persona briefs ──────────────────────────────────────
# When sending the persona context to the image prompt engineer / image
# generation API, we strip violence / death / tragedy references that
# trigger content moderation. Visuals matter, not backstories.
_VISUAL_FIRST = re.compile(
    r"(Killed|Dead|Death|Snap|Dust|Snapped|Died|Murdered|Killed.*?became|"
    r"Battle of.*?War|Bli[p]?ped|War of|Saved.*?from|Bombing|Massacre|"
    r"Blip|Thanos|crisis|attack|attacked|attacker|war|massacre|tragic|"
    r"sacrifice|exile|warfare|combat|battle|killer|assassin|blood|shoot|stab|"
    r"gun|bomb|terror|kill|dead|carnage|hospital|injury|wound|wounded|dying)",
    re.IGNORECASE,
)


def _strip_to_visual_identity(persona_text: str) -> str:
    """Reduce a persona's persona_prompt/persona_summary to a visual-only brief.

    Strip lines/sentences that mention violence, death, trauma, conflict,
    weapons, wars — anything that triggers third-party content moderation
    in image gen. Keep: physical appearance, costume, where they're from,
    how old they are, relationships that DON'T involve violence, voice cues,
    AND named-character visual identities (so "send me a picture of Aunt May"
    produces a description of Aunt May, not a generic old woman).
    """
    if not persona_text:
        return ""

    # Drop whole lines containing violence keywords
    lines = persona_text.splitlines()
    safe_lines = []
    for line in lines:
        if _VISUAL_FIRST.search(line):
            continue
        safe_lines.append(line)

    text = "\n".join(safe_lines)

    # Collapse extra blank lines from filtered ones
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    return text[:1200]


def _image_safe_persona_brief(twin) -> str:
    """Return a persona brief safe to send to image gen pipelines.

    Falls back to the full text if scrubbing produced nothing. Prefers
    persona_summary (the curated short version) over persona_prompt.
    Bumped to 1200 chars so named characters' visual identities (e.g.
    "Aunt May = Marisa Tomei, late-50s, brown hair, glasses...") flow
    through to the image prompt builder.
    """
    src = (twin.persona_summary or "").strip()
    if not src:
        src = (twin.persona_prompt or "").strip()
    return _strip_to_visual_identity(src)[:1200]


# Heuristics to detect "needs web search" messages
SEARCH_TRIGGERS = [
    r"\b(weather|forecast)\b",
    r"\b(news|today|this week|yesterday|latest)\b",
    r"\b(price|stock|crypto|score|game)\b",
    r"\b(when does|when is|when will)\b",
    r"\b(what is|what's|who is|who's|where is|where's)\b",
    r"\b(search|google|look up|find out)\b",
]

# Heuristics to detect "generate an image" requests
# These are explicit user requests — the LLM also has the option to decide, but
# we use this as a fast-path to avoid an LLM call when the intent is obvious.
IMAGE_GEN_TRIGGERS = [
    r"\b(send me (a|an|the)? (pic|picture|photo|image|selfie))\b",
    r"\b(show me (a|an|the)? (pic|picture|photo|image))\b",
    r"\b(generate|create|draw|paint) (me )?(a|an|the)?\s*(pic|picture|photo|image|drawing|illustration|one)\b",
    # "draw/paint/make me a X" (where X is anything visual — sunset, cat, etc.)
    r"\b(draw|paint) (me )?(a|an|the)?\s+\w+",
    r"\b(make|create) (me )?(a|an|the)?\s+(photo|picture|selfie|portrait|drawing|illustration|sketch)\b",
    r"\b(can i see (a|an|the)? (pic|picture|photo|image))\b",
    r"\b(what do you look like|how do you look|send a photo of yourself)\b",
    r"\b(send (a|me) (pic|picture|photo|image|selfie))\b",
    # /image command (note: no \b before / because it's non-word)
    r"^/image\b|\s/image\b",
    # ── Natural-speech variations (added 2026-09-28) ────────────────────
    # Whisper sometimes drops the verb ("send me a picture" → "let me a
    # picture"), and users ask casually ("give me a pic", "show me a photo",
    # "let me see a picture"). These 4 patterns cover the common cases
    # while staying narrow enough to avoid false positives.
    r"\b(let me (have|see)?\s*(a|an|the)?\s+(pic|picture|photo|image|selfie))\b",
    r"\b(give me (a|an|the)?\s+(pic|picture|photo|image|selfie))\b",
    r"\b(show me (a|an|the|your)?\s+(pic|picture|photo|image|selfie))\b",
    r"\b(i want (a|an|the)?\s+(pic|picture|photo|image|selfie))\b",
]


@dataclass
class TwinReply:
    text: str
    audio: bytes
    conversation_id: uuid.UUID
    turn_id: uuid.UUID
    memories_used: list[str]
    web_search_used: bool
    # v1.1+ — image features
    generated_image: GenImgResult | None = None  # If we generated an image for this turn
    image_description: str | None = None  # If the user sent an image we analyzed
    user_image_bytes: bytes | None = None  # The user's attached image (for re-sending)


class TwinService:
    """The main orchestrator. Owns the conversation flow end-to-end."""

    def __init__(
        self,
        llm: OllamaClient,
        tts: TTSService,
        memory: MemoryService,
        persona: PersonaService,
        search: SearchService,
        image_gen: ImageGenService | None = None,
        image_understand: ImageUnderstandService | None = None,
        look: LookService | None = None,
    ):
        self.llm = llm
        self.tts = tts
        self.memory = memory
        self.persona = persona
        self.search = search
        self.image_gen = image_gen
        self.image_understand = image_understand
        # v2.1.0: look service. Lazy default via get_look_service() so
        # tests / scripts that don't pass one still work — the look
        # path is purely additive (returns None if no canonical set).
        self.look = look
        self.settings = get_settings()
        # Strong references to the fire-and-forget background tasks.
        # asyncio only holds a weak reference to a running task, so a
        # task that is not referenced anywhere can be garbage collected
        # mid-execution.
        self._background_tasks: set[asyncio.Task] = set()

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
        # v1.1+ image features
        user_image_bytes: bytes | None = None,
        user_image_mime: str = "image/jpeg",
    ) -> TwinReply:
        """The main entry point. Process one user message and return a reply.

        Args:
            user_text: What the user said (already transcribed if voice).
            user_audio_duration_s: If voice, how long the audio was.
            is_voice: Whether this came in as a voice message.
            user_image_bytes: Optional attached image (from Telegram photo).
            user_image_mime: MIME type of the attached image.
        """
        # ── RAW MODE CHECK FIRST — before any DB work or history load ──
        # This is the bulletproof raw path. If CHAT_MODE=raw is set in the
        # container env (any source — .env, docker-compose, manual -e),
        # we skip EVERYTHING and just call the LLM with the user's text.
        # No history. No persona. No system prompt. No memory. No search.
        import os
        if os.environ.get("CHAT_MODE", "").strip().lower() == "raw":
            messages = [{"role": "user", "content": user_text}]
            # Don't send system field at all. Sending system="" or
            # system=" " makes Ollama activate LLaMA's built-in default
            # prompt, which gives the "I am LLaMA, an AI assistant..."
            # response. Omitting system lets the model's Modelfile
            # SYSTEM directive take effect (which for
            # draganis/vanessa-clean3 is empty, so the model responds
            # from its uncensored training data).
            twin_text = await self.llm.chat(
                messages=messages,
                system=None,
                temperature=0.9,
                top_p=0.92,
                top_k=60,
                repeat_penalty=1.15,
            )
            # Persist the turn so conversation history stays consistent
            conversation = await self.get_or_create_conversation(db, user)
            turn = Turn(
                conversation_id=conversation.id,
                user_id=user.id,
                user_text=user_text,
                user_audio_duration_s=user_audio_duration_s,
                user_audio_was_voice=is_voice,
                twin_text=twin_text,
            )
            db.add(turn)
            await db.flush()
            try:
                turn.embedding = await self.llm.embed(
                    f"User: {user_text}\nTwin: {twin_text}"
                )
            except Exception:
                pass
            conversation.message_count += 1
            await db.commit()

            # Synthesize audio so Telegram gets a voice reply, not text-only.
            # Use the user's selected voice if they have one, else default.
            audio = None
            active_voice_id = None
            try:
                # Look up twin for voice resolution
                twin_stmt_local = select(Twin).where(Twin.user_id == user.id)
                twin_local = (await db.execute(twin_stmt_local)).scalar_one_or_none()
                if twin_local and self.tts:
                    from app.services.tts import (
                        resolve_fallback_voice_for_provider,
                        resolve_voice_for_provider,
                    )
                    active_voice_id, _ = resolve_voice_for_provider(
                        twin_local, self.tts.provider
                    )
                    audio = await self.tts.synthesize(
                        text=twin_text,
                        voice_id=active_voice_id,
                        fallback_voice_id=resolve_fallback_voice_for_provider(
                            twin_local, self.tts.provider
                        ),
                    )
            except Exception as e:
                logger.warning("raw_mode_tts_failed", error=str(e))
                audio = None

            logger.info(
                "raw_mode_reply",
                user_id=str(user.id),
                model=self.llm.llm_model,
                response_len=len(twin_text),
                audio_generated=audio is not None,
            )

            # ── Image gen in raw mode ──
            # Raw mode skips persona/memory/search but image gen still works.
            # The user is asking for a pic, we generate one and ship it.
            generated_image = None
            if (
                self.image_gen is not None
                and self._wants_image(user_text)
            ):
                try:
                    # Build image prompt using the same persona-aware
                    # engineer but without the persona context block
                    # (we have no persona in raw mode).
                    image_prompt = await self._build_image_prompt(
                        user_request=user_text,
                        context=f"User said: {user_text}\nTwin replied: {twin_text}",
                        preserve_subject=False,
                    )
                    aspect = self._pick_aspect_ratio(user_text)
                    generated_image = await self.image_gen.generate(
                        prompt=image_prompt,
                        aspect_ratio=aspect,
                        reference_image_bytes=None,
                    )
                    # Persist
                    img_row = GeneratedImage(
                        user_id=user.id,
                        conversation_id=conversation.id,
                        turn_id=turn.id,
                        prompt=image_prompt,
                        aspect_ratio=aspect,
                        storage_path=str(generated_image.saved_path)
                        if generated_image.saved_path
                        else None,
                    )
                    db.add(img_row)
                    await db.commit()
                    logger.info(
                        "raw_mode_image_generated",
                        user_id=str(user.id),
                        prompt_len=len(image_prompt),
                        aspect=aspect,
                    )
                except Exception as e:
                    logger.warning(
                        "raw_mode_image_gen_failed",
                        error=str(e),
                    )
                    generated_image = None

            return TwinReply(
                text=twin_text,
                audio=audio,
                conversation_id=conversation.id,
                turn_id=turn.id,
                memories_used=[],
                web_search_used=False,
                generated_image=generated_image,
                image_description=None,
                user_image_bytes=user_image_bytes,
            )

        # Get twin
        twin_stmt = select(Twin).where(Twin.user_id == user.id)
        twin = (await db.execute(twin_stmt)).scalar_one_or_none()
        if not twin:
            raise ValueError("User has no twin; complete onboarding first")

        # Get or create conversation
        conversation = await self.get_or_create_conversation(db, user)

        # Build context — fall back to the same direct persona used at
        # onboarding, NOT the corporate "friendly AI companion" boilerplate.
        # In raw mode, skip this entirely — no system prompt at all.
        base_prompt = twin.persona_prompt
        if not base_prompt or "friendly AI companion" in base_prompt or "digital twin" in base_prompt.lower():
            from app.api.onboarding import DEFAULT_PERSONA_PROMPT
            base_prompt = DEFAULT_PERSONA_PROMPT.format(
                twin_name=twin.name or "friend"
            )
            # Persist the upgraded prompt so we don't re-fallback next turn
            twin.persona_prompt = base_prompt
            await db.commit()
        # v3.2.0: append the persona-mode modifier (if any). The base
        # prompt is preserved verbatim; the mode adds tone guidance
        # on top. See services/persona_modes.py for the rules.
        from app.services.persona_modes import build_system_prompt
        system_prompt = build_system_prompt(base_prompt, twin.persona_mode)

        # Append tool capabilities so the LLM knows what it can actually do.
        # Without this, the model will say "I don't have that capability"
        # when the user asks for images, voice, etc. — even though we DO have
        # the tools wired up.
        # v6.0.0: include image gen, voice/TTS, web search, memory.
        tool_capabilities = []
        if self.image_gen is not None:
            # Image gen is available if either ComfyUI is reachable OR the
            # MiniMax API key is set. We don't pre-flight-check ComfyUI
            # here (would slow down every turn), we just check that the
            # service object exists. The actual provider chain is in
            # ImageGenService.provider_chain.
            has_minimax = bool(getattr(self.image_gen, "api_key", ""))
            has_comfyui = bool(
                getattr(self.image_gen, "provider_chain", [])
                and "comfyui" in getattr(self.image_gen, "provider_chain", [])
            )
            if has_minimax or has_comfyui:
                tool_capabilities.append(
                    "You CAN generate images, but only when the user EXPLICITLY "
                    "asks with words like 'pic', 'picture', 'photo', 'image', or "
                    "'selfie' (e.g. 'send me a pic of MJ', 'show me a photo of "
                    "Aunt May'). For ALL other replies (jokes, comments on previous "
                    "images, general chat), just respond in text — do NOT offer, "
                    "describe, or pretend to send images. "
                    "When the user does ask for an image: keep your text reply to "
                    "1-2 SHORT sentences that stand on their own. Do NOT include "
                    "code blocks (```...```), ASCII art, fake image placeholders, "
                    "filenames like 'twin_00003_.png', or markdown formatting that "
                    "would not render in plain text. The system attaches the real "
                    "image separately — your text just frames it."
                )
        if self.tts is not None:
            tool_capabilities.append(
                "You CAN speak. Your text replies are automatically converted to "
                "voice messages — no need to explain this to the user."
            )
        if tool_capabilities:
            system_prompt = (
                system_prompt
                + "\n\n# Your capabilities\n"
                + "\n".join(f"- {cap}" for cap in tool_capabilities)
            )

        # ── v1.1: If user sent an image, analyze it first ──
        image_description: str | None = None
        if user_image_bytes and self.image_understand:
            try:
                understanding = await self.image_understand.understand(
                    image_bytes=user_image_bytes,
                    prompt=(
                        "You are looking at a photo your friend just sent you. "
                        "Describe what you see in a natural, conversational way — "
                        "as if you're reacting to it in the moment. Mention the "
                        "subject, the setting, the mood, anything notable. "
                        "Be specific but not robotic. 2-4 sentences max."
                    ),
                    mime_type=user_image_mime,
                )
                image_description = understanding.description
                logger.info(
                    "user_image_understood",
                    user_id=str(user.id),
                    desc_len=len(image_description),
                )
            except Exception as e:
                logger.warning("user_image_understand_failed", error=str(e))
                image_description = None

        # If we understood an image, prepend the description to the user_text
        # so the LLM has the context.
        effective_user_text = user_text
        if image_description:
            effective_user_text = (
                f"[Image content: {image_description}]\n\n"
                f"User message about the image: {user_text or '(no text — just the image)'}"
            )

        # Recall relevant memories (skip in raw mode)
        memory_context = ""
        if os.environ.get("CHAT_MODE", "").strip().lower() != "raw":
            memory_context = await self.memory.get_relevant_context(db, user.id, effective_user_text)

        # Web search if needed (skip in raw mode)
        search_context = ""
        web_search_used = False
        if os.environ.get("CHAT_MODE", "").strip().lower() != "raw" and self._needs_search(effective_user_text):
            search_context = await self.search.search_summary(effective_user_text, max_results=3)
            web_search_used = bool(search_context)

        # Build full system prompt with context
        full_system = system_prompt
        if memory_context:
            full_system += f"\n\n{memory_context}"
        if search_context:
            full_system += f"\n\n{search_context}"

        # Build message history (last N turns)
        history = await self._get_history(db, conversation)

        # ── Fit the prompt to the model's context window ──
        # The role-play model's template refuses a history it cannot
        # render, and Ollama truncates an over-long prompt in a way that
        # breaks the alternation the template insists on. The symptom is
        # an HTTP 400 that reaches the user as "Something went wrong on
        # my end". So the history is trimmed here, against the model's
        # real num_ctx, before the prompt is ever built.
        context_tokens = self.settings.ollama_context_tokens
        try:
            context_tokens = await self.llm.context_length()
        except Exception as e:  # noqa: BLE001
            logger.warning("context_length_lookup_failed", error=str(e))

        history_pairs = [(t.user_text or "", t.twin_text or "") for t in history]
        kept = trim_history_to_context(
            history_pairs,
            system_text=full_system,
            user_text=effective_user_text,
            context_tokens=context_tokens,
            reply_tokens=200,  # max_tokens for the reply
        )
        if len(kept) < len(history_pairs):
            logger.info(
                "history_trimmed_for_context",
                kept=len(kept),
                dropped=len(history_pairs) - len(kept),
                context_tokens=context_tokens,
            )

        messages = []
        for turn_user, turn_twin in kept:
            messages.append({"role": "user", "content": turn_user})
            messages.append({"role": "assistant", "content": turn_twin})
        messages.append({"role": "user", "content": effective_user_text})

        # ── v4.1.0: Skill dispatcher ──
        # Between memory retrieval and the LLM call, decide whether
        # this turn should invoke a skill. The dispatcher is a small
        # decision layer; in v4.1.0 with no skills loaded it returns
        # `no_skill` and the chat path proceeds identically to v4.0.0.
        # When skills ship (v4.3.0+), the dispatcher will return
        # INVOKE for matching turns; the runner will handle the
        # skill's LLM call separately. For now, we just log the
        # decision so we have a trace.
        from app.services.skill_dispatcher import dispatch as skill_dispatch
        try:
            skill_decision = await skill_dispatch(
                user_message=effective_user_text,
                user_id=user.id,
            )
            logger.info(
                "skill_dispatch_decision",
                user_id=str(user.id),
                kind=skill_decision.kind.value,
                skill_id=skill_decision.skill_id,
                confidence=skill_decision.confidence,
                rationale=skill_decision.rationale,
                elapsed_ms=skill_decision.elapsed_ms,
            )
        except Exception as e:
            # Dispatcher errors must NOT break the chat path.
            # v3.0's "chat must always work" principle applies here.
            logger.warning("skill_dispatch_failed", error=str(e))
            skill_decision = None

        # ── v4.2.0: SkillEvaluator (the always-on learning loop) ──
        # Run on every turn. If the user is asking for something no
        # skill handles, or gave thumbs-down to a skill's output, the
        # evaluator records the signal so the scheduler can surface
        # a proposal at next 1-ping/week. This is the "user said
        # the same thing 3 times -> becomes a skill" pipeline.
        # Per the design, this MUST be silent and ≤50ms per turn.
        from app.services.skill_evaluator import evaluate_turn
        try:
            eval_result = evaluate_turn(
                user_message=effective_user_text,
                matched_skill_id=(
                    skill_decision.skill_id
                    if skill_decision is not None and skill_decision.kind.value == "invoke"
                    else None
                ),
            )
            logger.info(
                "skill_evaluator_decision",
                user_id=str(user.id),
                gap_signal=eval_result.gap_signal.should_record_gap_signal
                    if eval_result.gap_signal else False,
                proposed_topic=eval_result.gap_signal.proposed_topic
                    if eval_result.gap_signal else "",
                feedback_type=eval_result.feedback_type,
            )
        except Exception as e:
            # Evaluator errors must NOT break the chat path either.
            logger.warning("skill_evaluator_failed", error=str(e))

        # Generate reply
        logger.info(
            "twin_generating",
            user_id=str(user.id),
            n_history=len(history),
            has_memories=bool(memory_context),
            has_search=web_search_used,
            has_image=bool(image_description),
        )
        # ── The GPU arbiter ──
        # The role-play model and SDXL cannot both be resident on a 12 GB
        # card (9.6 GiB vs 6.34 GiB). The arbiter releases SDXL if the
        # model still needs the card. It is a no-op when the model is
        # already resident, which is the common case.
        await get_gpu_arbiter().acquire_llm()

        # The estimate above is deliberately conservative, but if it is
        # still wrong the template refuses the prompt and the turn dies.
        # Halving the history and trying again turns that into a shorter
        # conversation rather than a failed turn.
        chat_messages = messages
        for attempt in range(3):
            try:
                twin_text = await self.llm.chat(
                    messages=chat_messages,
                    system=full_system,
                    # Higher temperature + larger top_k/p + lower repeat_penalty makes
                    # Spider-Man feel more alive — more variety in openers and
                    # phrasing, less "Hi there! It's me, Spider-Man" canned
                    # repetition. We still cap max_tokens at 200 to keep voice
                    # messages concise.
                    temperature=1.1,
                    top_p=0.96,           # nucleus sampling — keeps responses on-topic
                    top_k=90,             # larger window → more variety per turn
                    repeat_penalty=1.05,  # softened from 1.15 — was killing variety
                    max_tokens=200,       # Voice messages should be concise
                )
                break
            except ContextWindowExceeded:
                n_pairs = (len(chat_messages) - 1) // 2
                if attempt == 2 or n_pairs < 4:
                    raise
                drop = max(1, n_pairs // 4)
                chat_messages = chat_messages[2 * drop :]
                logger.warning(
                    "context_overflow_retry",
                    attempt=attempt,
                    dropped_pairs=drop,
                    remaining_pairs=(len(chat_messages) - 1) // 2,
                )

        # ── v1.1: If user asked for an image, generate it ──
        generated_image: GenImgResult | None = None
        # True only when SDXL actually had the card. A reference photo
        # (a Marvel character from the local library) never touches the
        # GPU, so the role-play model is still resident after it.
        sdxl_used = False
        if self.image_gen and self._wants_image(user_text):
            # If the user is asking for a named MCU character (e.g. "MJ",
            # "Aunt May", "Spider-Man"), serve a real actor photo from
            # the local library instead of relying on SDXL to draw the
            # face — which it can't do reliably. SDXL still handles
            # non-character requests (flowers, scenes, generic art).
            #
            # The library has TWO photo variants per character:
            #   <slug>/costume/  — character in iconic costume (Iron Man armor)
            #   <slug>/actor/    — actor portrait / press shot
            # Default is set per alias ("Iron Man" -> costume, "Tom Holland"
            # -> actor) and can be overridden by user phrases like "in street
            # clothes" or "in costume".
            from app.services.reference_photos import (
                apply_context_override,
                character_display,
                find_character,
                load_random_photo,
            )
            from app.services.persona_presets import detect_persona_slug
            # Look up characters for the ACTIVE persona. So if the user
            # is in the Batman persona and asks for "Iron Man", it won't
            # match Batman's alias list — fall through to SDXL.
            persona_slug = (
                detect_persona_slug(twin.persona_prompt)
                if twin and twin.persona_prompt
                else "spider-man"
            )
            match = find_character(user_text, persona_slug=persona_slug)
            if match:
                char_slug, default_context = match
                context = apply_context_override(user_text, default_context)
                photo_result = None
                try:
                    photo_result = load_random_photo(
                        char_slug, context=context, persona_slug=persona_slug
                    )
                except Exception as e:
                    logger.warning(
                        "reference_photo_load_failed",
                        error=str(e),
                        character=char_slug,
                        persona=persona_slug,
                    )
                if photo_result:
                    photo_bytes, mime_type = photo_result
                    saved_path = (
                        self.image_gen.storage_dir / f"{uuid.uuid4().hex}.jpg"
                    )
                    saved_path.write_bytes(photo_bytes)
                    display = character_display(char_slug)
                    generated_image = GenImgResult(
                        image_bytes=photo_bytes,
                        mime_type=mime_type,
                        prompt=f"reference photo of {display} ({context})",
                        aspect_ratio="1:1",
                        size="1024x1024",
                        generation_id=f"ref-{uuid.uuid4().hex[:8]}",
                        duration_ms=0,
                        saved_path=saved_path,
                    )
                    img_row = GeneratedImage(  # DB model
                        user_id=user.id,
                        prompt=f"reference photo of {display} ({context})",
                        user_request=user_text,
                        aspect_ratio="1:1",
                        size="1024x1024",
                        file_path=str(saved_path),
                        generation_duration_ms=0,
                    )
                    db.add(img_row)
                    logger.info(
                        "reference_photo_served",
                        user_id=str(user.id),
                        character=char_slug,
                        context=context,
                        size_bytes=len(photo_bytes),
                    )

            # ── SDXL fallback (only if no reference photo was used) ──
            if generated_image is None:
                try:
                    # v2.1.0: Load the user's canonical look reference (if any)
                    # so MiniMax's subject_reference keeps the twin's face
                    # consistent across all generated images. If no look is
                    # set, this is None and image gen runs as before (v1.2
                    # backward-compatible behavior).
                    look_ref: bytes | None = None
                    if self.look is not None:
                        try:
                            look_ref = await self.look.get_reference_bytes(db, user)
                        except Exception as e:
                            logger.warning("look_ref_load_failed", error=str(e))
                            look_ref = None

                    # Have the LLM write a more detailed image prompt for MiniMax
                    # based on the user's request and the conversation context.
                    # Include the persona summary so character-aware requests
                    # (e.g. "send me a selfie" while Spider-Man persona is active)
                    # generate a character-consistent image.
                    persona_brief = _image_safe_persona_brief(twin)
                    ctx_lines = [
                        f"User said: {user_text}",
                        f"Twin replied: {twin_text}",
                    ]
                    if persona_brief:
                        ctx_lines.append(
                            f"Active persona (so the image matches who they are): {persona_brief}"
                        )
                    image_prompt = await self._build_image_prompt(
                        user_request=user_text,
                        context="\n".join(ctx_lines),
                        preserve_subject=look_ref is not None,
                    )
                    # Determine aspect ratio: portrait for selfie/portrait requests,
                    # landscape for "view"/"scene", square for everything else.
                    aspect = self._pick_aspect_ratio(user_text)

                    # SDXL needs ~6.34 GiB and the role-play model is
                    # holding ~9.6 GiB, so the arbiter swaps them: the
                    # model comes off the card, SDXL goes on, and the
                    # model is warmed back up in the background once
                    # SDXL is released.
                    async with get_gpu_arbiter().image_slot():
                        generated_image = await self.image_gen.generate(
                            prompt=image_prompt,
                            aspect_ratio=aspect,
                            reference_image_bytes=look_ref,
                        )
                    sdxl_used = True
                    # Persist to DB
                    img_row = GeneratedImage(
                        user_id=user.id,
                        prompt=image_prompt,
                        user_request=user_text,
                        aspect_ratio=generated_image.aspect_ratio,
                        size=generated_image.size,
                        file_path=str(generated_image.saved_path) if generated_image.saved_path else "",
                        generation_duration_ms=generated_image.duration_ms,
                    )
                    db.add(img_row)
                    logger.info(
                        "image_generated",
                        user_id=str(user.id),
                        duration_ms=generated_image.duration_ms,
                        aspect=aspect,
                    )
                except Exception as e:
                    logger.warning("image_gen_failed_in_turn", error=str(e))
                    generated_image = None

        # Synthesize to audio. Voice ID depends on the active TTS provider
        # — each provider has its own voice catalog. resolve_voice_for_provider
        # picks the right one for the current TTS_PROVIDER setting.
        from app.services.tts import (
            resolve_fallback_voice_for_provider,
            resolve_voice_for_provider,
        )

        active_voice_id, _ = resolve_voice_for_provider(twin, self.tts.provider)
        audio = await self.tts.synthesize(
            text=twin_text,
            voice_id=active_voice_id,
            fallback_voice_id=resolve_fallback_voice_for_provider(
                twin, self.tts.provider
            ),
        )

        # Persist the turn
        turn = Turn(
            conversation_id=conversation.id,
            user_id=user.id,
            user_text=user_text,
            user_audio_duration_s=user_audio_duration_s,
            user_audio_was_voice=is_voice,
            twin_text=twin_text,
            twin_voice_id=active_voice_id,
        )
        db.add(turn)
        await db.flush()  # Get the turn.id for memory references

        # Embed the turn for semantic search
        turn.embedding = await self.llm.embed(f"User: {effective_user_text}\nTwin: {twin_text}")

        # Update conversation
        conversation.message_count += 1
        conversation.transcript = (conversation.transcript or []) + [
            {
                "user": user_text,
                "twin": twin_text,
                "at": datetime.now(timezone.utc).isoformat(),
                "had_image": bool(user_image_bytes),
                "image_description": image_description,
            }
        ]

        # Update twin stats
        twin.total_messages += 1

        await db.commit()
        await db.refresh(turn)

        # ── Memory extraction ──
        # After a photo request the card has just swapped SDXL out, and
        # the role-play model has to be loaded back before anything can
        # use it -- about 15 s. Holding the reply hostage to that is a
        # poor trade, so in that case the extraction is deferred to a
        # background task and the reply goes out immediately.
        #
        # Without a photo the model is already resident, the extraction
        # costs about a second, and it stays inline so that the next
        # turn sees the memory it just produced.
        if sdxl_used:
            task = asyncio.create_task(
                self._extract_memories_in_background(
                    user_id=user.id,
                    turn_id=turn.id,
                    user_text=turn.user_text,
                    twin_text=twin_text,
                )
            )
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)
        else:
            await self._extract_and_store_memories(db, user, turn, twin_text)

        # Build memory reference list (for logging)
        memory_ids = [str(m.id) for m, _ in await self.memory.recall(db, user.id, effective_user_text)]

        return TwinReply(
            text=twin_text,
            audio=audio,
            conversation_id=conversation.id,
            turn_id=turn.id,
            memories_used=memory_ids,
            web_search_used=web_search_used,
            generated_image=generated_image,
            image_description=image_description,
            user_image_bytes=user_image_bytes,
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

    async def _extract_memories_in_background(
        self,
        user_id: uuid.UUID,
        turn_id: uuid.UUID,
        user_text: str,
        twin_text: str,
    ) -> None:
        """Extract memories after the reply has already gone out.

        Used after a photo request. The card has just swapped SDXL out
        and the role-play model has to be loaded back before anything can
        run on it -- about 15 s -- and the user should not wait for that.

        It runs in the background, so it gets its own database session:
        the request's session is closed when the reply is returned.
        """
        try:
            # The arbiter's slot keeps this clear of an image request.
            # The two cannot both have the card, and the arbiter is what
            # hands it over.
            async with get_gpu_arbiter().llm_slot():
                async with AsyncSessionLocal() as db:
                    memories = await self.persona.extract_memories_from_turn(
                        db=db,
                        user_id=user_id,
                        user_text=user_text,
                        twin_text=twin_text,
                    )
                    if not memories:
                        return
                    for m in memories:
                        m["source_type"] = "conversation"
                    await self.memory.add_batch(
                        db=db,
                        user_id=user_id,
                        memories=memories,
                        source_turn_id=turn_id,
                    )
                    logger.info(
                        "memories_extracted",
                        user_id=str(user_id),
                        turn_id=str(turn_id),
                        n=len(memories),
                        deferred=True,
                    )
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "memory_extraction_failed", error=str(e), turn_id=str(turn_id)
            )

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

    def _wants_image(self, text: str) -> bool:
        """Quick heuristic: is the user asking us to generate an image?

        Catches obvious cases like "send me a pic" without burning an LLM
        call. For ambiguous cases, the LLM might still decide to call
        image_gen — that's a v1.2 feature (proper tool calling).
        """
        text_lower = text.lower().strip()
        if not text_lower:
            return False
        return any(re.search(pattern, text_lower) for pattern in IMAGE_GEN_TRIGGERS)

    def _pick_aspect_ratio(self, text: str) -> str:
        """Pick the right aspect ratio based on what the user is asking for."""
        text_lower = text.lower()
        # Group / crew / team shots — need wide to fit everyone
        if re.search(
            r"\b(the (crew|team|gang|squad|whole|whole gang|whole crew)|"
            r"(everyone|everybody|all of them|all of you|the avengers|the justice league|"
            r"the fellowship|the bat.family|the avengers))\b",
            text_lower,
        ):
            return "16:9"
        # Two-subject shots need vertical to fit both — portrait orientation
        # gives more room for stacked composition than landscape would.
        if re.search(
            r"\b(you (and|with)|us (together|both)|me and|both of you|the two of you|you two)\b",
            text_lower,
        ):
            return "3:4"
        # Portrait / selfie / me
        if re.search(r"\b(selfie|portrait|me|myself|headshot|my face)\b", text_lower):
            return "3:4"  # Slightly taller than square, good for portraits
        # Wide / landscape / view / scene
        if re.search(r"\b(view|scene|landscape|panorama|skyline|beach|mountain|forest|city)\b", text_lower):
            return "16:9"  # Wide
        # Vertical / story
        if re.search(r"\b(story|stories|vertical|tall)\b", text_lower):
            return "9:16"
        # Default
        return "1:1"

    async def _build_image_prompt(
        self, user_request: str, context: str, preserve_subject: bool = False
    ) -> str:
        """Use the LLM to rewrite a user's casual request into a detailed
        image generation prompt. Falls back to the raw request if LLM fails.

        Example:
            user: "send me a pic of the beach"
            → "A photorealistic wide shot of a tropical beach at golden hour,
              turquoise water, soft white sand, a few palm trees casting long
              shadows, no people, cinematic lighting, 4k, shallow depth of
              field"

        If `preserve_subject` is True (v2.1+), the prompt is suffixed
        with a face-conservation instruction that pairs with the
        `subject_reference` field sent to MiniMax. This tells the model
        to keep the same face across the new scene.
        """
        try:
            detailed = await self.llm.generate(
                prompt=(
                    "You are an expert image prompt engineer. Rewrite the user's "
                    "request into a single detailed image generation prompt for "
                    "an AI image model. Follow these rules:\n"
                    "1. Be specific about subject, setting, lighting, style, mood\n"
                    "2. Mention composition (wide shot, close-up, portrait, etc.)\n"
                    "3. ALWAYS specify photorealistic, cinematic, 4k — NEVER "
                    "cartoonish, illustration, anime, comic, painterly, sketch, "
                    "stylized, or 3D-render. The user wants photo realism.\n"
                    "4. Output ONLY the prompt text, no preamble, no quotes\n"
                    "5. Keep it under 100 words\n"
                    "6. If the request is ambiguous, pick a reasonable interpretation\n"
                    "7. NEVER include text like 'no text' or 'without text' unless the user asked\n"
                    "8. NEVER include 'as an AI' or meta-references\n"
                    "9. CRITICAL: If an 'Active persona' is provided in the context, "
                    "describe the SUBJECT in terms that match the persona (e.g. the "
                    "Spider-Man persona means a young man in a red and blue spider "
                    "costume, not a generic male; Batman persona means a tall man in "
                    "a black bat suit). Use the persona's classic visual identity.\n"
                    "10. For selfie/portrait requests, default to close-up, head and "
                    "shoulders, eye contact with camera, natural lighting unless told "
                    "otherwise.\n"
                    "11. TWO-SUBJECT requests (the user mentions 'you and X', 'us', "
                    "'with X', 'me and X', 'both of you'): include BOTH subjects "
                    "clearly in the frame. Describe each subject's visual identity "
                    "fully. Use a wider composition (medium shot, two-shot) so "
                    "both fit. Make them naturally posed together, looking at the "
                    "camera or interacting.\n"
                    "12. If the user names another character (e.g. 'Stark', "
                    "'Batman', 'Tony Stark', 'MJ', 'Aunt May', 'Thor'), describe "
                    "that character with their classic visual identity too — not "
                    "a generic person. The persona is who the twin is, but other "
                    "named characters should also be recognizable.\n"
                    "13. SOLO character requests (the user says 'a pic of MJ', "
                    "'send me her', 'just her', 'a picture of Batman'): describe "
                    "ONLY the named character, NOT the persona. The persona is "
                    "the photographer/narrator, not in the shot. Frame the named "
                    "character alone in their natural setting.\n"
                    "14. GROUP shots (the user says 'the crew', 'the team', "
                    "'the whole gang', 'everyone', 'the Avengers', 'the Justice "
                    "League', 'the Fellowship'): include ALL canonical members "
                    "of the relevant team. For the Avengers that's Iron Man, "
                    "Captain America, Thor, Hulk, Black Widow, Hawkeye. For "
                    "Spider-Man's supporting cast, include MJ, Aunt May, Ned, "
                    "Harry, Mary Jane. Use a wide group shot composition so "
                    "everyone fits naturally.\n"
                    "15. The user might say it casually ('loose' language): "
                    "'send me one with stark', 'show me mj', 'pic of you guys', "
                    "'the whole crew', 'a selfie with my boy Thor'. Match the "
                    "casual tone in the framing (relaxed poses, candid moment, "
                    "natural expressions, not stiff posing) but KEEP the visual "
                    "identities recognizable.\n\n"
                    f"Context: {context}\n\n"
                    f"User request: {user_request}\n\n"
                    "Image prompt:"
                ),
                temperature=0.7,
                max_tokens=250,
                # Prompt engineering is not role-play -- keep it off the
                # heavy model.
                model=self.llm.utility_model,
            )
            prompt = detailed.strip().strip('"').strip("'") or user_request
        except Exception as e:
            logger.warning("image_prompt_build_failed", error=str(e))
            prompt = user_request

        # v2.1.0: if we have a canonical look reference, append a
        # face-conservation instruction. MiniMax's subject_reference
        # field is what actually preserves the face; this suffix just
        # reinforces the intent in the prompt itself.
        if preserve_subject:
            prompt = (
                f"{prompt}, "
                f"same person as the reference, preserve face and hairstyle"
            )
        return prompt

    async def process_turn_with_image(
        self,
        db: AsyncSession,
        user: User,
        user_text: str,
        user_image_bytes: bytes,
        user_image_mime: str = "image/jpeg",
    ) -> TwinReply:
        """Convenience wrapper for image-in turns.

        The main `process_turn` already accepts `user_image_bytes` — this is
        just a clearer call site for bot handlers.
        """
        return await self.process_turn(
            db=db,
            user=user,
            user_text=user_text,
            user_audio_duration_s=None,
            is_voice=False,
            user_image_bytes=user_image_bytes,
            user_image_mime=user_image_mime,
        )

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
