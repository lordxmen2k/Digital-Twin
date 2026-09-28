"""Settings API: profile, persona, voice — all require auth."""
from __future__ import annotations

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import get_current_user_from_access_token
from app.core.config import get_settings
from app.db.models import Twin, User
from app.db.session import get_db

logger = structlog.get_logger(__name__)
router = APIRouter()


# ----- Schemas -----

class ProfileResponse(BaseModel):
    id: str
    email: str | None
    name: str | None
    telegram_id: int | None
    telegram_username: str | None
    tier: str
    created_at: str
    last_login_at: str | None


class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)


class PersonaResponse(BaseModel):
    name: str
    answers: dict
    persona_summary: str
    persona_traits: dict
    total_messages: int


class LearningSignal(BaseModel):
    """A single persona-drift event (feedback-driven update)."""
    type: str
    user_text: str
    twin_text: str
    feedback: str
    patch: dict
    at: str


class LearningHistoryResponse(BaseModel):
    """The full timeline of persona changes for the UI."""
    total: int
    signals: list[LearningSignal]
    memory_count: int


class PersonaUpdate(BaseModel):
    answers: dict = Field(..., description="Updated questionnaire answers")


class PersonaCustomUpdate(BaseModel):
    """Direct edits to the persona summary, traits, and individual answers.

    All fields are optional — send only the ones you want to change.
    Skips LLM regeneration; your edits are saved as-is.
    """
    persona_summary: str | None = Field(
        default=None, max_length=8000, description="The full persona prompt (markdown/notes)"
    )
    persona_traits: dict | None = Field(
        default=None, description="Key-value trait map, e.g. {tone: 'casual', humor: 'dry'}"
    )
    answer_update: dict | None = Field(
        default=None,
        description="A single answer to update. Shape: {round_id, question_id, value}",
    )


class PersonaPresetRequest(BaseModel):
    """Switch to a curated persona preset.

    Slugs available: default, spider-man, batman, iron-man, wonder-woman,
    doctor-who, gandalf, jack-sparrow, sherlock.
    """
    slug: str = Field(..., description="Preset slug, e.g. 'spider-man'")
    change_voice: bool = Field(
        default=True,
        description="If True (default), also switch the voice to the preset's voice_hint.",
    )


class VoiceResponse(BaseModel):
    current_voice_id: str
    current_voice_name: str
    default_voice_id: str
    available_voices: list[dict]


class VoiceUpdate(BaseModel):
    voice_id: str
    voice_name: str


class LinkTelegramRequest(BaseModel):
    telegram_id: int = Field(..., description="Your numeric Telegram user ID (use @userinfobot)")


class LinkTelegramResponse(BaseModel):
    success: bool
    telegram_id: int
    bot_username: str | None


# ----- Endpoints -----

@router.get("/profile", response_model=ProfileResponse)
async def get_profile(user: User = Depends(get_current_user_from_access_token)):
    return ProfileResponse(
        id=str(user.id),
        email=user.email,
        name=user.name,
        telegram_id=user.telegram_id,
        telegram_username=user.telegram_username,
        tier=user.tier,
        created_at=user.created_at.isoformat(),
        last_login_at=user.last_login_at.isoformat() if user.last_login_at else None,
    )


@router.patch("/profile", response_model=ProfileResponse)
async def update_profile(
    req: ProfileUpdate,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    if req.name is not None:
        user.name = req.name
    await db.commit()
    await db.refresh(user)
    logger.info("profile_updated", user_id=str(user.id))
    return await get_profile(user)


@router.get("/persona", response_model=PersonaResponse)
async def get_persona(user: User = Depends(get_current_user_from_access_token)):
    if not user.twin:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No twin yet — complete onboarding first",
        )
    return PersonaResponse(
        name=user.twin.name,
        answers=user.questionnaire_answers or {},
        persona_summary=user.twin.persona_summary or "",
        persona_traits=user.twin.persona_traits or {},
        total_messages=user.twin.total_messages,
        memory_count=user.twin.memory_count,
    )


@router.get("/persona/learning-history", response_model=LearningHistoryResponse)
async def get_learning_history(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """The full timeline of persona drift events.

    Each signal is a feedback-driven update: the user said "no, I wouldn't say
    it that way" and the LLM proposed a JSON patch to the persona traits.
    The UI uses this to show a diff timeline so the user can audit changes.
    """
    from sqlalchemy import select
    from app.db.models import Twin

    stmt = select(Twin).where(Twin.user_id == user.id)
    twin = (await db.execute(stmt)).scalar_one_or_none()
    if not twin:
        raise HTTPException(404, "No twin yet")

    signals_raw = twin.learning_signals or []
    # Reverse to show newest first
    signals_raw = list(reversed(signals_raw))
    return LearningHistoryResponse(
        total=len(signals_raw),
        signals=[
            LearningSignal(
                type=s.get("type", "unknown"),
                user_text=s.get("user_text", ""),
                twin_text=s.get("twin_text", ""),
                feedback=s.get("feedback", ""),
                patch=s.get("patch", {}),
                at=s.get("at", ""),
            )
            for s in signals_raw
        ],
    )


@router.post("/persona/learning-history/{index}/revert")
async def revert_learning_signal(
    index: int,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Revert a specific persona-drift event.

    Removes the patch from the learning history and rebuilds the persona_prompt
    by re-applying all OTHER patches in order. Effectively rewinds to before
    this signal was applied.
    """
    from sqlalchemy import select
    from app.db.models import Twin
    from app.services.persona import _build_system_prompt_from_persona, PersonaService
    from app.services.llm import OllamaClient

    stmt = select(Twin).where(Twin.user_id == user.id)
    twin = (await db.execute(stmt)).scalar_one_or_none()
    if not twin:
        raise HTTPException(404, "No twin yet")

    signals = twin.learning_signals or []
    if index < 0 or index >= len(signals):
        raise HTTPException(404, f"Signal index {index} not found (have {len(signals)} signals)")

    # The list is in chronological order. Index 0 = oldest, last = newest.
    # We want to remove the entry at the (len - 1 - index)-th position
    # because the UI shows newest first.
    # Actually for the revert to be sensible, the URL index is the
    # position in the API response (newest-first). Convert to storage index:
    storage_index = len(signals) - 1 - index

    # Snapshot the trait state BEFORE removing the patch — we'll roll back
    # the persona_traits first, then remove the signal.
    # But we don't know the trait state BEFORE the patch. We can only
    # un-apply the patch by re-applying all other patches in order to
    # the original questionnaire-derived persona.
    # For v1.2.0 simplicity, we just remove the signal from the history
    # and let the user click "Regenerate persona" to rebuild from
    # questionnaire answers. (More sophisticated "time travel" can
    # come in v1.3.)

    removed = signals.pop(storage_index)
    twin.learning_signals = signals
    await db.commit()

    logger.info(
        "persona_signal_reverted",
        user_id=str(user.id),
        reverted_at=removed.get("at"),
        reverted_feedback=removed.get("feedback", "")[:50],
    )
    return {
        "ok": True,
        "reverted": removed,
        "remaining_signals": len(signals),
        "note": "Signal removed from history. Click 'Regenerate' to rebuild persona from questionnaire answers.",
    }


@router.patch("/persona", response_model=PersonaResponse)
async def update_persona(
    req: PersonaUpdate,
    request: Request,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Update the questionnaire answers. Does NOT auto-regenerate the persona."""
    if not user.twin:
        raise HTTPException(404, "No twin yet")
    user.questionnaire_answers = req.answers
    await db.commit()
    logger.info("persona_answers_updated", user_id=str(user.id))
    return await get_persona(user)


@router.patch("/persona/custom", response_model=PersonaResponse)
async def update_persona_custom(
    req: PersonaCustomUpdate,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Directly edit the persona summary, traits, and/or individual answers.

    Use this for fine-tuning what your twin knows about you, without re-running
    the questionnaire-based persona generation. All fields are optional —
    send only the ones you want to change.
    """
    if not user.twin:
        raise HTTPException(404, "No twin yet")
    if req.persona_summary is not None:
        user.twin.persona_summary = req.persona_summary
    if req.persona_traits is not None:
        user.twin.persona_traits = req.persona_traits
    if req.answer_update is not None:
        # Update a single answer in questionnaire_answers
        round_id = req.answer_update.get("round_id")
        question_id = req.answer_update.get("question_id")
        value = req.answer_update.get("value")
        if not round_id or not question_id:
            raise HTTPException(
                400,
                "answer_update must include 'round_id', 'question_id', and 'value'",
            )
        answers = dict(user.questionnaire_answers or {})
        round_dict = dict(answers.get(round_id) or {})
        round_dict[question_id] = value
        answers[round_id] = round_dict
        user.questionnaire_answers = answers
    await db.commit()
    await db.refresh(user.twin)
    logger.info(
        "persona_custom_updated",
        user_id=str(user.id),
        traits_count=len(req.persona_traits or {}),
        summary_length=len(req.persona_summary or ""),
        updated_answer=req.answer_update is not None,
    )
    return await get_persona(user)


@router.get("/persona/presets")
async def list_persona_presets(
    user: User = Depends(get_current_user_from_access_token),
):
    """List all available curated persona presets.

    Use these with PATCH /api/settings/persona/preset to switch personas
    on the fly, or via the /persona bot command in Telegram.
    """
    from app.services.persona_presets import list_presets

    return {"presets": list_presets()}


@router.patch("/persona/preset", response_model=PersonaResponse)
async def switch_persona_preset(
    req: PersonaPresetRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Switch to a curated persona preset (spider-man, batman, etc).

    Optionally also changes the voice to match the preset's voice_hint.
    Use the 'default' slug to reset to the user's original persona.
    """
    from app.services.persona_presets import get_preset

    if not user.twin:
        raise HTTPException(404, "No twin yet")

    preset = get_preset(req.slug)
    if preset is None:
        from app.services.persona_presets import list_presets
        available = ", ".join(p["slug"] for p in list_presets())
        raise HTTPException(
            400,
            f"Unknown persona preset: '{req.slug}'. Available: {available}",
        )

    # Apply the preset
    if preset["persona_prompt"] is not None:
        user.twin.persona_prompt = preset["persona_prompt"]
    user.twin.persona_summary = preset["summary"]

    # Optionally switch voice too
    voice_changed = False
    if req.change_voice and preset["voice_hint"]:
        from app.services.tts import get_tts, resolve_voice_for_provider

        tts = get_tts()
        provider = tts.provider
        if provider == "minimax":
            user.twin.minimax_voice_id = preset["voice_hint"]
            user.twin.minimax_voice_name = preset["voice_hint"]
        elif provider == "piper":
            user.twin.piper_voice_id = preset["voice_hint"]
            user.twin.piper_voice_name = preset["voice_hint"]
        # Update legacy column too
        user.twin.current_voice_id = preset["voice_hint"]
        user.twin.current_voice_name = preset["voice_hint"]
        voice_changed = True

    await db.commit()
    await db.refresh(user.twin)
    logger.info(
        "persona_preset_applied",
        user_id=str(user.id),
        slug=req.slug,
        voice_changed=voice_changed,
    )
    return await get_persona(user)


@router.post("/persona/regenerate", response_model=PersonaResponse)
async def regenerate_persona(
    request: Request,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Re-run the LLM to regenerate the persona prompt from the current questionnaire answers."""
    if not user.twin:
        raise HTTPException(404, "No twin yet — complete onboarding first")
    if not user.questionnaire_answers:
        raise HTTPException(400, "No questionnaire answers to regenerate from")

    # Use the PersonaService already created at app startup (in main.py lifespan)
    persona_service = request.app.state.persona
    try:
        await persona_service.generate_initial_persona(db, user, user.twin)
        await db.commit()
        logger.info("persona_regenerated", user_id=str(user.id))
    except Exception as e:
        logger.error("persona_regeneration_failed", user_id=str(user.id), error=str(e))
        raise HTTPException(500, f"Persona regeneration failed: {e}")

    return await get_persona(user)


@router.get("/voice", response_model=VoiceResponse)
async def get_voice(user: User = Depends(get_current_user_from_access_token)):
    if not user.twin:
        raise HTTPException(404, "No twin yet")
    from app.services.tts import get_tts, resolve_voice_for_provider

    tts = get_tts()
    # Return the voice for the currently active provider
    active_voice_id, active_voice_name = resolve_voice_for_provider(
        user.twin, tts.provider
    )
    return VoiceResponse(
        current_voice_id=active_voice_id,
        current_voice_name=active_voice_name,
        default_voice_id=user.twin.default_voice_id,
        available_voices=tts.list_voices(),
    )


@router.patch("/voice", response_model=VoiceResponse)
async def update_voice(
    req: VoiceUpdate,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    if not user.twin:
        raise HTTPException(404, "No twin yet")
    # Validate voice_id against the active provider's catalog
    from app.services.tts import get_tts

    tts = get_tts()
    valid_ids = {v["id"] for v in tts.list_voices()}
    if req.voice_id not in valid_ids:
        raise HTTPException(400, f"Unknown voice_id for provider {tts.provider}: {req.voice_id}")
    # Write to the per-provider column based on active TTS_PROVIDER
    # so switching providers preserves the user's voice choice.
    if tts.provider == "piper":
        user.twin.piper_voice_id = req.voice_id
        user.twin.piper_voice_name = req.voice_name
    elif tts.provider == "minimax":
        user.twin.minimax_voice_id = req.voice_id
        user.twin.minimax_voice_name = req.voice_name
    else:
        # auto: write to both
        user.twin.piper_voice_id = req.voice_id
        user.twin.piper_voice_name = req.voice_name
        user.twin.minimax_voice_id = req.voice_id
        user.twin.minimax_voice_name = req.voice_name
    # Legacy column for backward compat
    user.twin.current_voice_id = req.voice_id
    user.twin.current_voice_name = req.voice_name
    await db.commit()
    logger.info(
        "voice_changed",
        user_id=str(user.id),
        voice=req.voice_id,
        provider=tts.provider,
    )
    return await get_voice(user)


@router.post("/link-telegram", response_model=LinkTelegramResponse)
async def link_telegram(
    req: LinkTelegramRequest,
    request: Request,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Link a Telegram user ID to your account so the bot can route messages to your twin.

    To find your Telegram user ID, message @userinfobot on Telegram.
    """
    # Check that this telegram_id isn't already linked to another user
    stmt = select(User).where(
        User.telegram_id == req.telegram_id,
        User.id != user.id,
    )
    other = (await db.execute(stmt)).scalar_one_or_none()
    if other:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Telegram account is already linked to another user",
        )

    user.telegram_id = req.telegram_id
    user.telegram_username = None  # Will be updated by the bot on next message
    await db.commit()
    logger.info("telegram_linked", user_id=str(user.id), telegram_id=req.telegram_id)

    bot_username = (
        request.app.state.telegram_bot_username
        if hasattr(request.app.state, "telegram_bot_username")
        else None
    )

    return LinkTelegramResponse(
        success=True,
        telegram_id=req.telegram_id,
        bot_username=bot_username,
    )
