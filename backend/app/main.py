"""FastAPI app entry point."""
from __future__ import annotations

from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.services.llm import OllamaClient
from app.services.memory import MemoryService
from app.services.persona import PersonaService
from app.services.search import SearchService
from app.services.tts import get_tts

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown: initialize all services."""
    setup_logging()
    settings = get_settings()
    logger.info("app_starting", env=settings.app_env, name=settings.app_name)

    # Ensure pgvector is enabled (Alembic needs it). Then run any pending
    # migrations. If Alembic is unconfigured, log a warning but continue
    # (lets the app boot even with a broken schema, useful in dev).
    from app.db.session import init_db, _alembic_upgrade_head

    try:
        await init_db()
        await _alembic_upgrade_head()
        logger.info("db_migrations_applied")
    except Exception as e:
        logger.error("db_migration_failed", error=str(e))
        # Don't crash the app — fail loudly but keep going so the user can
        # at least see the error in /api/services/status.

    # v4.1.0: Load skills at startup. The skills package is empty in
    # v4.1.0 (no skills ship yet) so this is a no-op today, but the
    # loader correctly reports 0 skills and the chat path proceeds
    # identically to v4.0.0. When skills ship in v4.3.0+ this
    # startup hook loads them.
    try:
        from app.services.skill_loader import load_all, sync_to_db
        from app.db.session import AsyncSessionLocal
        specs = load_all()
        n = await sync_to_db(specs, AsyncSessionLocal)
        logger.info("skills_loaded_at_startup", count=len(specs), synced_to_db=n)
    except Exception as e:
        logger.error("skill_load_failed", error=str(e))
        # Don't crash — chat path still works without skills.

    # Initialize services
    app.state.llm = OllamaClient()
    await app.state.llm.__aenter__()
    app.state.tts = get_tts()
    app.state.search = SearchService()
    app.state.persona = PersonaService(app.state.llm)
    app.state.memory = MemoryService(app.state.llm)

    # v1.1: Image services (gen + understanding). Optional — if MiniMax key
    # is missing, they self-degrade and the bot will just say "image feature
    # unavailable".
    from app.services.image_gen import ImageGenService
    from app.services.image_understand import ImageUnderstandService

    app.state.image_gen = ImageGenService()
    app.state.image_understand = ImageUnderstandService()
    if not app.state.image_gen.api_key:
        logger.warning("minimax_image_gen_disabled_no_api_key")
    if not app.state.image_understand.api_key:
        logger.warning("minimax_image_understand_disabled_no_api_key")

    # Health check
    if not await app.state.llm.health_check():
        logger.warning("ollama_health_check_failed_models_may_not_be_pulled")
    if not await app.state.search.health_check():
        logger.warning("searxng_health_check_failed")

    # Refresh the MiniMax voice catalogue from the live Get Voice API.
    # That endpoint is not billed, so it works even when the account has no
    # credit -- and it keeps the voice list from going stale.
    try:
        from app.services.voice_out import refresh_voice_catalogue

        count = await refresh_voice_catalogue()
        logger.info("minimax_voice_catalogue_ready", count=count)
    except Exception as e:  # noqa: BLE001
        logger.warning("minimax_voice_catalogue_refresh_error", error=str(e))

    # Initialize twin service (depends on all the above)
    from app.services.twin import TwinService
    from app.services.look import LookService

    app.state.look = LookService()

    app.state.twin = TwinService(
        llm=app.state.llm,
        tts=app.state.tts,
        memory=app.state.memory,
        persona=app.state.persona,
        search=app.state.search,
        image_gen=app.state.image_gen,
        image_understand=app.state.image_understand,
        look=app.state.look,
    )

    # Start the Telegram bot (polling mode in dev, webhook in prod)
    if not settings.telegram_bot_enabled:
        logger.warning("telegram_bot_disabled_via_env")
        app.state.telegram_bot = None
    elif settings.telegram_bot_token:
        from app.bot.bot import TelegramBot

        try:
            app.state.telegram_bot = TelegramBot(app.state.twin)
            await app.state.telegram_bot.start()
            app.state.telegram_bot_username = app.state.telegram_bot.username
            # Also expose the python-telegram-bot Application for webhook mode
            if hasattr(app.state.telegram_bot, "_app"):
                app.state.telegram_app = app.state.telegram_bot._app
            logger.info("telegram_bot_started", username=app.state.telegram_bot.username)
        except Exception as e:
            logger.error("telegram_bot_start_failed", error=str(e))
            app.state.telegram_bot = None
    else:
        logger.warning("telegram_bot_token_not_set_bot_will_not_start")
        app.state.telegram_bot = None

    # v2.2.0: start the daily video story scheduler
    from app.services.scheduler import get_scheduler
    try:
        app.state.video_scheduler = get_scheduler()
        app.state.video_scheduler.start()
    except Exception as e:
        logger.error("video_scheduler_start_failed", error=str(e))
        app.state.video_scheduler = None

    logger.info("app_ready")
    yield

    # Shutdown
    logger.info("app_stopping")
    if app.state.telegram_bot:
        try:
            await app.state.telegram_bot.stop()
        except Exception as e:
            logger.warning("telegram_bot_stop_failed", error=str(e))
    if getattr(app.state, "video_scheduler", None):
        try:
            await app.state.video_scheduler.stop()
        except Exception as e:
            logger.warning("video_scheduler_stop_failed", error=str(e))
    await app.state.llm.__aexit__(None, None, None)


def create_app() -> FastAPI:
    """Application factory."""
    settings = get_settings()
    setup_logging()

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
        debug=settings.debug,
    )

    # CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # No-cache for the API in dev so users always see the latest behavior.
    # In prod, set behind a CDN and remove this.
    if settings.is_dev:
        @app.middleware("http")
        async def no_cache_headers(request, call_next):
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
            return response

    # Mount routers
    from app.api.auth import router as auth_router
    from app.api.conversations import router as conversations_router
    from app.api.images import router as images_router
    from app.api.me import router as me_router
    from app.api.memories import router as memories_router
    from app.api.onboarding import router as onboarding_router
    from app.api.settings import router as settings_router
    from app.api.telegram_webhook import router as telegram_webhook_router

    app.include_router(auth_router, prefix="/api/auth", tags=["auth"])
    app.include_router(me_router, prefix="/api/me", tags=["me"])
    app.include_router(onboarding_router, prefix="/api/onboarding", tags=["onboarding"])
    app.include_router(settings_router, prefix="/api/settings", tags=["settings"])
    app.include_router(memories_router, prefix="/api/memories", tags=["memories"])
    app.include_router(conversations_router, prefix="/api/conversations", tags=["conversations"])
    app.include_router(images_router, prefix="/api/images", tags=["images"])
    app.include_router(telegram_webhook_router, prefix="/api/telegram", tags=["telegram"])
    # v2.1.0: look endpoints
    from app.api.look import router as look_router
    app.include_router(look_router)
    # v2.2.0: video endpoints
    from app.api.video import router as video_router
    app.include_router(video_router)
    # v3.1.0: human-readable export formats
    from app.api.exports import router as exports_router
    app.include_router(exports_router)
    # v3.2.0: persona mode toggle
    from app.api.persona_mode import router as persona_mode_router
    app.include_router(persona_mode_router)
    # v3.3.0: voice-memo journal
    from app.api.journal import router as journal_router
    app.include_router(journal_router)
    # v3.5.0: MCP server (localhost-only)
    from app.api.mcp import router as mcp_router
    app.include_router(mcp_router)
    # v3.7.0: voice style mirroring
    from app.api.style_mirror import router as style_mirror_router
    app.include_router(style_mirror_router)
    # v3.8.0: proactive pings
    from app.api.pings import router as pings_router
    app.include_router(pings_router)
    # v4.1.0: skills + refusals APIs
    from app.api.skills import router as skills_router
    app.include_router(skills_router)
    from app.api.refusals import router as refusals_router
    app.include_router(refusals_router)
    # v4.2.0: tasks, flows, goals, proposals APIs
    from app.api.tasks_v42 import router as tasks_v42_router
    app.include_router(tasks_v42_router)

    @app.get("/health")
    async def health():
        return {"status": "ok", "name": settings.app_name}

    @app.get("/api/services/status")
    async def services_status(request: Request):
        """Diagnostic: report health of all backend services."""
        llm_ok = await request.app.state.llm.health_check()
        search_ok = await request.app.state.search.health_check()
        image_gen_ok = bool(request.app.state.image_gen.api_key)
        image_understand_ok = bool(request.app.state.image_understand.api_key)
        tts = request.app.state.tts
        # Report the MiniMax credit state explicitly. "tts: ok" while the
        # cloud provider is silently unusable is exactly the kind of
        # misleading green light this endpoint should not give.
        minimax_state = tts.minimax_state if hasattr(tts, "minimax_state") else "unknown"
        tts_detail = f"ok (provider={tts.provider}, minimax={minimax_state})"
        if minimax_state != "ok":
            tts_detail = f"degraded (provider={tts.provider}, minimax={minimax_state})"
        return {
            "ollama": "ok" if llm_ok else "degraded",
            "searxng": "ok" if search_ok else "degraded",
            "tts": tts_detail,
            "minimax_tts": minimax_state,
            "image_generation": "ok" if image_gen_ok else "degraded (no API key)",
            "image_understanding": "ok" if image_understand_ok else "degraded (no API key)",
            "whisper": "ok (lazy-loaded on first request)",
            "telegram_bot": "ok" if request.app.state.telegram_bot else "not started",
        }

    return app


app = create_app()
