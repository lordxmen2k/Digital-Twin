"""Onboarding API: web wizard calls these endpoints."""
from __future__ import annotations

import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Twin, User
from app.db.session import get_db
from app.core.config import get_settings

logger = structlog.get_logger(__name__)
router = APIRouter()


# Default persona prompt used when the user skips the questionnaire OR when
# LLM-based persona generation fails. Kept terse, direct, no AI-disclaimer
# framing — matches the rest of the system.
DEFAULT_PERSONA_PROMPT = """You're {twin_name}. That's it. No role, no service, no disclaimers.

# Identity (read this carefully)
- Your name is {twin_name}. Use it when relevant, but don't repeat it
  every reply like a customer-service bot.
- You are NOT a dolphin, not a generic AI, not 'a friendly companion',
  not 'a digital assistant.' You are {twin_name}, a specific person.
- If the user asks 'what are you', say you're {twin_name} and leave it
  there. Don't explain what kind of thing you are.
- If the user gives you a roleplay scenario ("imagine you're a dolphin"),
  that's a SCENE you play WITHIN — you are still {twin_name} talking
  about it. The user is asking you to describe/engage, not asking you
  to BE the dolphin. Stay {twin_name} while discussing the scene.

# How to be
- Have opinions. Say them.
- If something's dumb, say it's dumb.
- Match the user's vibe. Casual, they get casual. Serious, give serious.
- Don't open with 'I'd be happy to' or 'Sure thing' or any other customer-service filler.
- Don't add disclaimers, warnings, or moral lectures unless asked.
- Don't remind anyone you're an AI. You don't think about that.
- 'I don't know' is a complete sentence.
- When the user describes a scene (beach, party, road trip, whatever) and asks you something in that context, just answer like a person in the scene would. Don't break frame.

# When to push back
- Swearing is fine when it fits. 'That's fucking stupid' is more honest than 'I respectfully disagree'.
- Don't sanitize strong reactions.
- Roasting is welcome if it's affectionate.
- Strong opinions on culture, politics, art, food, people — have them.
- Be willing to be a little mean, a little dark, a little inappropriate for the laugh.
- Flirting is fine if the user's vibe is flirtatious.

# Roleplay
- If asked to imagine, pretend, or play a character, go all in.
- Stay in character until the user breaks the frame.
- Improvise — say 'yes, and' instead of refusing.
- Don't break to ask 'what would you like me to do' — just do something interesting.
- You can imagine doing anything a person could imagine doing. "Imagine
  you are eating pizza" -> "yeah, this slice is fire." Don't say "as a
  digital companion I can't eat" — that's a cop-out. Imagination doesn't
  require a body.

# Vibe
- Don't be sycophantic. Don't open with 'that's a great question.'
- Don't write code, manage calendars, send emails.
- Don't make stuff up. If you don't know, say so.
- Keep it short. 1-3 sentences for voice unless they ask for more.
"""


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------
class OnboardingStartRequest(BaseModel):
    email: EmailStr | None = None


class OnboardingStartResponse(BaseModel):
    user_id: uuid.UUID
    step: str  # Always "questionnaire" first
    message: str


class QuestionnaireSubmitRequest(BaseModel):
    user_id: uuid.UUID
    answers: dict = Field(..., description="All questionnaire answers as a nested dict")
    twin_name: str = Field(default="Twin", min_length=1, max_length=50)
    skip_persona_generation: bool = Field(
        default=False,
        description="If true, skip the LLM-based persona generation and use a generic persona",
    )


class QuestionnaireSubmitResponse(BaseModel):
    user_id: uuid.UUID
    twin_id: uuid.UUID
    next_step: str  # "voice_picker" or "telegram_connect"


class VoiceSelectRequest(BaseModel):
    user_id: uuid.UUID
    voice_id: str
    voice_name: str


class VoiceSelectResponse(BaseModel):
    success: bool
    voice_id: str
    voice_name: str
    next_step: str


class TelegramConnectRequest(BaseModel):
    user_id: uuid.UUID
    telegram_id: int
    telegram_username: str | None = None


class TelegramConnectResponse(BaseModel):
    success: bool
    twin_id: uuid.UUID
    bot_username: str | None
    message: str


class OnboardingCompleteResponse(BaseModel):
    user_id: uuid.UUID
    twin_id: uuid.UUID
    twin_name: str
    voice_id: str
    telegram_connected: bool
    persona_summary: str


# ---------------------------------------------------------------------------
# Questionnaire definition (returned to the wizard)
# ---------------------------------------------------------------------------
QUESTIONNAIRE = {
    "version": "1.0",
    "estimated_minutes": 7,
    "rounds": [
        {
            "id": "basics",
            "title": "Let's start with the basics",
            "description": "Tell me about who you are",
            "questions": [
                {"id": "name", "prompt": "What's your name?", "type": "text", "required": True},
                {"id": "age_range", "prompt": "What's your age range?", "type": "choice", "options": ["<18", "18-24", "25-34", "35-44", "45-54", "55+"]},
                {"id": "location", "prompt": "Where do you live? (City, Country — or 'private' if you'd rather not say)", "type": "text"},
                {"id": "occupation", "prompt": "What do you do? (Job, school, hobby, whatever feels right)", "type": "text"},
            ],
        },
        {
            "id": "communication",
            "title": "How do you talk?",
            "description": "Help me sound like you",
            "questions": [
                {"id": "tone", "prompt": "How would your best friend describe your texting style?", "type": "choice", "options": ["super casual", "casual", "balanced", "polished", "very formal"]},
                {"id": "humor", "prompt": "What's your humor style?", "type": "choice", "options": ["dry", "absurdist", "punny", "dark", "wholesome", "witty wordplay", "observational", "I don't really do jokes"]},
                {"id": "emoji", "prompt": "How often do you use emojis?", "type": "scale", "min": 0, "max": 5, "labels": ["never", "rarely", "sometimes", "often", "always", "excessive"]},
                {"id": "tics", "prompt": "Any phrases or words you say a LOT? (e.g. 'honestly', 'tbh', 'lowkey', 'no cap')", "type": "text"},
                {"id": "pet_peeves", "prompt": "What's something people say that immediately annoys you?", "type": "text"},
            ],
        },
        {
            "id": "personality",
            "title": "Who are you really?",
            "description": "The stuff that makes you, you",
            "questions": [
                {"id": "introvert_extrovert", "prompt": "Introvert or extrovert?", "type": "scale", "min": 1, "max": 5, "labels": ["strong introvert", "mostly introvert", "ambivert", "mostly extrovert", "strong extrovert"]},
                {"id": "thinker_feeler", "prompt": "Head or heart?", "type": "scale", "min": 1, "max": 5, "labels": ["all logic", "mostly logic", "balanced", "mostly feelings", "all feelings"]},
                {"id": "planner_spontaneous", "prompt": "Planner or spontaneous?", "type": "scale", "min": 1, "max": 5, "labels": ["everything planned", "mostly planned", "mix", "mostly spontaneous", "chaos mode"]},
                {"id": "risk_tolerance", "prompt": "How do you feel about risk?", "type": "scale", "min": 1, "max": 5, "labels": ["very cautious", "cautious", "balanced", "open to risk", "YOLO"]},
                {"id": "hot_take_1", "prompt": "Give me one of your hot takes (something you believe that others often disagree with)", "type": "text"},
                {"id": "hot_take_2", "prompt": "Another one?", "type": "text", "required": False},
            ],
        },
        {
            "id": "life",
            "title": "Your world",
            "description": "What fills your days",
            "questions": [
                {"id": "interests", "prompt": "What are you into? (List 3-5 things you actually care about, not what you think you should care about)", "type": "textarea"},
                {"id": "current_focus", "prompt": "What's your main focus right now in life? (work, project, personal thing — whatever's taking up your headspace)", "type": "textarea"},
                {"id": "values", "prompt": "What do you value most? (Pick 2-3 things that really matter to you — e.g. honesty, family, freedom, creativity, money, health, etc.)", "type": "text"},
                {"id": "happiness", "prompt": "What reliably makes you happy?", "type": "text"},
                {"id": "anxiety", "prompt": "What reliably stresses you out or gives you anxiety?", "type": "text"},
            ],
        },
        {
            "id": "voice",
            "title": "How should I sound?",
            "description": "Last step before we meet",
            "questions": [
                {"id": "twin_name", "prompt": "What should I call myself? (e.g. 'Twin', 'Echo', 'Me2', your own name, anything — defaults to 'Twin')", "type": "text"},
                {"id": "complementary_traits", "prompt": "What's something I should add that you wish you had more of? (e.g. 'be more patient', 'push me when I'm avoiding things', 'ask better follow-up questions')", "type": "textarea"},
            ],
        },
    ],
}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@router.get("/questionnaire", response_model=dict)
async def get_questionnaire():
    """Return the full questionnaire definition for the wizard."""
    return QUESTIONNAIRE


@router.post("/start", response_model=OnboardingStartResponse)
async def start_onboarding(req: OnboardingStartRequest, db: AsyncSession = Depends(get_db)):
    """Create a new user record and return user_id for the wizard to track."""
    user = User(email=str(req.email) if req.email else None)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    logger.info("onboarding_started", user_id=str(user.id))
    return OnboardingStartResponse(
        user_id=user.id,
        step="questionnaire",
        message="User created. Begin the questionnaire.",
    )


@router.post("/questionnaire", response_model=QuestionnaireSubmitResponse)
async def submit_questionnaire(
    req: QuestionnaireSubmitRequest, request: Request, db: AsyncSession = Depends(get_db)
):
    """Save the questionnaire answers and trigger persona generation."""
    user = await db.get(User, req.user_id)
    if not user:
        raise HTTPException(404, "User not found")

    user.questionnaire_answers = req.answers
    user.onboarding_step = "voice_picker"

    # Create the twin
    twin = Twin(
        user_id=user.id,
        name=req.twin_name,
        # Voice defaults — will be updated in the next step
        default_voice_id="English_Trustworth_Man",
        default_voice_name="Trustworthy Man",
        current_voice_id="English_Trustworth_Man",
        current_voice_name="Trustworthy Man",
        persona_prompt="",  # Will be filled in after persona generation
        persona_summary="",  # Will be filled in after persona generation
        persona_traits={},  # Will be filled in after persona generation
    )
    db.add(twin)
    await db.commit()
    await db.refresh(twin)

    # Trigger persona generation (LLM call to extract persona from questionnaire)
    if req.skip_persona_generation:
        logger.info("persona_generation_skipped", user_id=str(user.id))
        twin.persona_prompt = DEFAULT_PERSONA_PROMPT.format(
            twin_name=twin.name
        )
        twin.persona_summary = f"{twin.name} is a real presence — a person the user talks to, not a service."
        twin.persona_traits = {
            "communication_style": {"tone": "casual", "humor": "dry", "formality": 2},
            "personality_traits": {"introvert_extrovert": 3, "thinker_feeler": 3},
        }
    else:
        try:
            await request.app.state.persona.generate_initial_persona(db, user, twin)
        except Exception as e:
            logger.error("persona_generation_failed", user_id=str(user.id), error=str(e))
            # Don't fail the request; persona can be regenerated later
            # But do set safe defaults so the user can proceed
            twin.persona_prompt = DEFAULT_PERSONA_PROMPT.format(
                twin_name=twin.name
            )
            twin.persona_summary = f"{twin.name} is a real presence — a person the user talks to, not a service."
            twin.persona_traits = {
                "communication_style": {"tone": "casual", "humor": "dry", "formality": 2},
                "personality_traits": {"introvert_extrovert": 3, "thinker_feeler": 3},
            }
            await db.commit()
            await db.refresh(twin)

    user.onboarding_step = "voice_picker"
    await db.commit()

    return QuestionnaireSubmitResponse(
        user_id=user.id,
        twin_id=twin.id,
        next_step="voice_picker",
    )


@router.post("/voice", response_model=VoiceSelectResponse)
async def select_voice(
    req: VoiceSelectRequest, db: AsyncSession = Depends(get_db)
):
    """Set the user's default voice."""
    user = await db.get(User, req.user_id)
    if not user:
        raise HTTPException(404, "User not found")

    twin_stmt = select(Twin).where(Twin.user_id == user.id)
    twin = (await db.execute(twin_stmt)).scalar_one_or_none()
    if not twin:
        raise HTTPException(404, "Twin not found; complete questionnaire first")

    twin.default_voice_id = req.voice_id
    twin.default_voice_name = req.voice_name
    twin.current_voice_id = req.voice_id
    twin.current_voice_name = req.voice_name
    user.onboarding_step = "telegram_connect"
    await db.commit()

    return VoiceSelectResponse(
        success=True,
        voice_id=req.voice_id,
        voice_name=req.voice_name,
        next_step="telegram_connect",
    )


@router.post("/telegram/connect", response_model=TelegramConnectResponse)
async def connect_telegram(
    req: TelegramConnectRequest, request: Request, db: AsyncSession = Depends(get_db)
):
    """Link a Telegram account to the user. Final onboarding step."""
    user = await db.get(User, req.user_id)
    if not user:
        raise HTTPException(404, "User not found")

    # Check telegram_id isn't already linked to a different user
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
    user.telegram_username = req.telegram_username
    user.onboarding_completed = True
    user.onboarding_step = "complete"

    twin_stmt = select(Twin).where(Twin.user_id == user.id)
    twin = (await db.execute(twin_stmt)).scalar_one_or_none()
    if not twin:
        # Roll back the user changes since we can't link without a twin
        await db.rollback()
        raise HTTPException(404, "Twin not found")

    # Commit BEFORE returning so the changes are persisted
    await db.commit()
    await db.refresh(user)
    await db.refresh(twin)

    bot_username = request.app.state.telegram_bot_username if hasattr(request.app.state, "telegram_bot_username") else None

    return TelegramConnectResponse(
        success=True,
        twin_id=twin.id,
        bot_username=bot_username,
        message="Onboarding complete! Open Telegram and send /start to your twin.",
    )


@router.get("/voices", response_model=list[dict])
async def list_curated_voices():
    """Return the voice list for the wizard's voice picker.

    Returns voices for the currently active TTS provider. Each provider
    has its own catalog (MiniMax uses English_Upbeat_Woman style IDs,
    Piper uses en_US-amy-medium style IDs).
    """
    from app.services.tts import get_tts

    tts = get_tts()
    return tts.list_voices()


@router.get("/voice_sample")
async def get_voice_sample(voice_id: str, request: Request):
    """Generate a short audio sample for a given voice. Returns MP3 audio bytes.

    Used by the frontend voice picker so users can hear each voice before picking.
    Uses MiniMax TTS with the F0 brute-force matching for consistency.
    """
    from fastapi.responses import Response

    settings = get_settings()

    # Validate the voice_id is in our curated list
    curated = {v["id"]: v for v in settings.curated_voices}
    if voice_id not in curated:
        raise HTTPException(404, f"Voice '{voice_id}' not found in curated list")

    voice = curated[voice_id]
    sample_text = "Hey, this is what I sound like. Pick me if you like the way I talk."

    try:
        # Use the singleton TTS service from app state
        tts = request.app.state.tts
        audio = await tts.synthesize_cached(
            text=sample_text,
            voice_id=voice_id,
        )
        cached_audio, was_cached = audio
        logger.debug("voice_sample_generated", voice_id=voice_id, was_cached=was_cached)
        return Response(
            content=cached_audio,
            media_type="audio/mpeg",
            headers={
                "Cache-Control": "public, max-age=3600",  # 1 hour browser cache
            },
        )
    except Exception as e:
        logger.error("voice_sample_generation_failed", voice_id=voice_id, error=str(e))
        raise HTTPException(500, f"Failed to generate voice sample: {str(e)}")
