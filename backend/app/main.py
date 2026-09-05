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
from app.services.voice_out import TTSService

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown: initialize all services."""
    setup_logging()
    settings = get_settings()
    logger.info("app_starting", env=settings.app_env, name=settings.app_name)

    # Initialize database schema (idempotent — safe to call on every startup)
    from app.db.session import init_db

    await init_db()
    logger.info("db_schema_ready")

    # Initialize services
    app.state.llm = OllamaClient()
    await app.state.llm.__aenter__()
    app.state.tts = TTSService()
    app.state.search = SearchService()
    app.state.persona = PersonaService(app.state.llm)
    app.state.memory = MemoryService(app.state.llm)

    # Health check
    if not await app.state.llm.health_check():
        logger.warning("ollama_health_check_failed_models_may_not_be_pulled")
    if not await app.state.search.health_check():
        logger.warning("searxng_health_check_failed")

    # Initialize twin service (depends on all the above)
    from app.services.twin import TwinService

    app.state.twin = TwinService(
        llm=app.state.llm,
        tts=app.state.tts,
        memory=app.state.memory,
        persona=app.state.persona,
        search=app.state.search,
    )

    # Start the Telegram bot (polling mode in dev, webhook in prod)
    if settings.telegram_bot_token:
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

    logger.info("app_ready")
    yield

    # Shutdown
    logger.info("app_stopping")
    if app.state.telegram_bot:
        try:
            await app.state.telegram_bot.stop()
        except Exception as e:
            logger.warning("telegram_bot_stop_failed", error=str(e))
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

    # Mount routers
    from app.api.auth import router as auth_router
    from app.api.conversations import router as conversations_router
    from app.api.memories import router as memories_router
    from app.api.onboarding import router as onboarding_router
    from app.api.settings import router as settings_router
    from app.api.telegram_webhook import router as telegram_webhook_router

    app.include_router(auth_router, prefix="/api/auth", tags=["auth"])
    app.include_router(onboarding_router, prefix="/api/onboarding", tags=["onboarding"])
    app.include_router(settings_router, prefix="/api/settings", tags=["settings"])
    app.include_router(memories_router, prefix="/api/memories", tags=["memories"])
    app.include_router(conversations_router, prefix="/api/conversations", tags=["conversations"])
    app.include_router(telegram_webhook_router, prefix="/api/telegram", tags=["telegram"])

    @app.get("/health")
    async def health():
        return {"status": "ok", "name": settings.app_name}

    @app.get("/api/services/status")
    async def services_status(request: Request):
        """Diagnostic: report health of all backend services."""
        llm_ok = await request.app.state.llm.health_check()
        search_ok = await request.app.state.search.health_check()
        return {
            "ollama": "ok" if llm_ok else "degraded",
            "searxng": "ok" if search_ok else "degraded",
            "tts": "ok (MiniMax API key configured)" if request.app.state.tts.api_key else "degraded (no API key)",
            "whisper": "ok (lazy-loaded on first request)",
            "telegram_bot": "ok" if request.app.state.telegram_bot else "not started",
        }

    return app


app = create_app()
