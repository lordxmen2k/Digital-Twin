"""Telegram webhook endpoint (for production deployment with webhook mode)."""
from __future__ import annotations

import structlog
from fastapi import APIRouter, Request

logger = structlog.get_logger(__name__)
router = APIRouter()


@router.post("/webhook")
async def telegram_webhook(request: Request):
    """Receive updates from Telegram. The bot's updater is started in lifespan."""
    # When using webhooks, the python-telegram-bot library handles updates
    # via the Application's process_update method.
    if not hasattr(request.app.state, "telegram_app"):
        return {"ok": False, "error": "Telegram app not initialized"}
    update = await request.json()
    # Convert to telegram.Update and feed to the app
    from telegram import Update as TgUpdate

    tg_update = TgUpdate.de_json(update, request.app.state.telegram_app.bot)
    await request.app.state.telegram_app.process_update(tg_update)
    return {"ok": True}
