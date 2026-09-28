"""Telegram bot — voice-first AI companion.

Architecture:
- Uses python-telegram-bot v21+ async API
- Two modes: polling (dev) and webhook (prod)
- Voice messages are the primary input; text messages also supported
- All long-running ops (TTS, ASR, LLM) are async
- The bot holds no state of its own — all state lives in Postgres
"""
from __future__ import annotations

import asyncio
import io
import uuid
from datetime import datetime, timezone

import structlog
from sqlalchemy import select
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, Conflict
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import Conversation, Memory, Turn, Twin, User
from sqlalchemy.orm import selectinload
from app.db.session import AsyncSessionLocal
from app.services.llm import OllamaClient
from app.services.look import LookService
from app.services.memory import MemoryService
from app.services.persona import PersonaService
from app.services.search import SearchService
from app.services.twin import TwinService
from app.services.voice_out import TTSService
from app.services.voice_in import get_transcriber
from app.bot.look_handlers import cmd_look, on_look_callback
from app.bot.video_handlers import cmd_video, cmd_videos, cmd_video_settings
from app.bot.journal_handlers import (
    cmd_journal,
    cmd_journal_browse,
    cmd_journal_settings,
    on_journal_callback,
)
from app.services.persona_modes import (
    DEFAULT_MODE,
    get_mode_description,
    is_valid_mode,
    list_modes,
    normalize_mode,
)

logger = structlog.get_logger(__name__)


def _md_escape(text: str) -> str:
    """Escape special Markdown chars so voice names like 'English_Friendly_Guy'
    don't break the parser.

    Telegram's Markdown parser treats `_*[]` as markup. If they appear
    inside a string they're meant to be literal, Telegram sees an unclosed
    entity and BadRequest 400s.

    Used for any user / DB-derived string interpolated into a Markdown
    message. Bot-authored formatting (intentional *bold*, _italic_) is
    fine and shouldn't be escaped by this function.
    """
    if not text:
        return text
    # Escape each special char individually. We do NOT touch backticks
    # because the bot uses them for code paths in HELP_TEXT.
    for ch in ("_", "*", "[", "]", "`"):
        text = text.replace(ch, "\\" + ch)
    return text


async def _safe_reply(update, text: str, **kwargs):
    """send_message wrapper that retries with plain text if Markdown fails.

    Voice names, preset names, and any DB-derived string can contain
    underscores or asterisks that break Telegram's Markdown parser.
    Falling back to plain text keeps the bot responsive even when our
    formatting assumptions break.
    """
    parse_mode = kwargs.pop("parse_mode", ParseMode.MARKDOWN)
    try:
        return await update.effective_chat.send_message(
            text, parse_mode=parse_mode, **kwargs
        )
    except BadRequest as e:
        if "parse entities" in str(e).lower() or "can't find end" in str(e).lower():
            logger.warning("md_parse_failed_retry_plain", error=str(e), text_preview=text[:100])
            # Retry without parse_mode — Telegram renders it as plain text.
            return await update.effective_chat.send_message(text, **kwargs)
        raise


HELP_TEXT = """🎙️ *Your Digital Twin*

I learn from you. The more we talk, the more I sound like you.

*How to talk to me*
Just send a voice message. I'll reply with a voice message. That's the whole point.

*Slash commands*
/help — this menu
/chat — start a fresh conversation
/voice — change my voice (try different ones, set your favorite)
/voices — hear samples of all available voices
/look — set or change my visual look (v2.1)
/video `<scene>` — make a short video of me (v2.2, needs /look first)
/videos — see your recent videos (v2.2)
/video_settings — daily story on/off (v2.2)
/mode `[default|focused|playful|sincere]` — change my tone (v3.2)
/journal `<text>` — private voice-memo journal (v3.3, send voice or /journal <text>)
/journal_browse — see your recent journal entries
/journal_settings — enable/disable the journal + video hook
/forget — forget the last thing I said (and the memory of it)
/memory — see what I remember about you
/stats — how much I've learned
/settings — quick personality adjustments
/image `<description>` — ask me to generate a picture (or just say "send me a pic of...")
/upgrade — go Pro (unlimited messages, more voices, web search)

*Images*
🖼 *Send me a photo* — I'll describe what I see and react to it
🖼 *Ask for a picture* — I'll generate one and send it back ("send me a picture of the beach")
🖼 *With a look set* — every picture features the same face I chose with /look

*Tips*
• Long-press a voice message to save it
• Reply "not me" to any of my messages if I get something wrong — I'll learn
• Use /voice to try a different voice for a day, or make it permanent
• Use /look to pick a face; every image I send after that will look like me
• Image generation takes 5-15s, vision takes 2-5s

Have fun. I'm listening. 🎧"""


class TelegramBot:
    """Wraps a python-telegram-bot Application with all our handlers."""

    def __init__(self, twin_service: TwinService):
        self.twin = twin_service
        self.settings = get_settings()
        self.transcriber = get_transcriber()
        self._app: Application | None = None
        self._bot_username: str | None = None

    async def start(self) -> None:
        """Build and start the bot."""
        if not self.settings.telegram_bot_token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN not set in .env")

        builder = Application.builder().token(self.settings.telegram_bot_token)
        if self.settings.telegram_use_webhook and self.settings.telegram_webhook_url:
            # Webhook mode (production)
            builder = builder.webhook_url(self.settings.telegram_webhook_url)
        self._app = builder.build()
        self._register_handlers()
        bot_info = await self._app.bot.get_me()
        self._bot_username = bot_info.username
        logger.info("telegram_bot_started", username=self._bot_username)

        if self.settings.telegram_use_webhook:
            await self._app.start()
            await self._app.updater.start_webhook(
                listen="0.0.0.0",
                port=8443,
                url_path=self.settings.telegram_webhook_url.split("/")[-1],
                webhook_url=self.settings.telegram_webhook_url,
            )
        else:
            # Polling mode (dev)
            await self._app.initialize()
            await self._app.start()
            # Telegram rejects duplicate pollers with Conflict. The other
            # instance holds the lock until its long-poll times out (~30s).
            # We retry start_polling with exponential backoff indefinitely —
            # users should NEVER have to restart the backend to recover from
            # a momentary Conflict. When the other instance gives up or is
            # killed, our local bot will grab the lock and stay there.
            import asyncio
            backoff = 5  # seconds; doubles each failure
            max_backoff = 60
            while True:
                try:
                    await self._app.updater.start_polling()
                    break  # success — we're polling
                except Conflict as e:
                    logger.warning(
                        "telegram_bot_polling_locked_retrying",
                        username=self._bot_username,
                        backoff_seconds=backoff,
                        hint="Another instance has the polling lock. Waiting for it to time out.",
                    )
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, max_backoff)
        logger.info("telegram_bot_running")

    async def stop(self) -> None:
        if self._app:
            await self._app.updater.stop()
            await self._app.stop()
            await self._app.shutdown()
            logger.info("telegram_bot_stopped")

    @property
    def username(self) -> str | None:
        return self._bot_username

    def _register_handlers(self) -> None:
        assert self._app is not None
        self._app.add_handler(CommandHandler("start", self._cmd_start))
        self._app.add_handler(CommandHandler("help", self._cmd_help))
        self._app.add_handler(CommandHandler("chat", self._cmd_chat))
        self._app.add_handler(CommandHandler("voice", self._cmd_voice))
        self._app.add_handler(CommandHandler("voices", self._cmd_voices))
        self._app.add_handler(CommandHandler("forget", self._cmd_forget))
        self._app.add_handler(CommandHandler("memory", self._cmd_memory))
        self._app.add_handler(CommandHandler("stats", self._cmd_stats))
        self._app.add_handler(CommandHandler("settings", self._cmd_settings))
        self._app.add_handler(CommandHandler("upgrade", self._cmd_upgrade))
        self._app.add_handler(CommandHandler("image", self._cmd_image))
        # v6.0.0: persona preset picker
        self._app.add_handler(CommandHandler("persona", self._cmd_persona))
        # v2.1.0: look command
        self._app.add_handler(CommandHandler("look", cmd_look))
        # v2.2.0: video commands
        self._app.add_handler(CommandHandler("video", cmd_video))
        self._app.add_handler(CommandHandler("videos", cmd_videos))
        self._app.add_handler(CommandHandler("video_settings", cmd_video_settings))
        # v3.2.0: persona mode command
        self._app.add_handler(CommandHandler("mode", self._cmd_mode))
        # v3.3.0: voice-memo journal
        self._app.add_handler(CommandHandler("journal", cmd_journal))
        self._app.add_handler(CommandHandler("journal_browse", cmd_journal_browse))
        self._app.add_handler(CommandHandler("journal_settings", cmd_journal_settings))
        # v4.2.0: tasks, proactive flows, skill feedback, skill proposals, goals
        self._app.add_handler(CommandHandler("tasks", self._cmd_tasks))
        self._app.add_handler(CommandHandler("flows", self._cmd_flows))
        self._app.add_handler(CommandHandler("goals", self._cmd_goals))
        self._app.add_handler(CommandHandler("skill_proposals", self._cmd_skill_proposals))
        self._app.add_handler(CommandHandler("morning_brief", self._cmd_morning_brief))
        # Voice and text messages
        self._app.add_handler(MessageHandler(filters.VOICE, self._on_voice))
        self._app.add_handler(MessageHandler(filters.AUDIO, self._on_voice))
        self._app.add_handler(MessageHandler(filters.PHOTO, self._on_photo))
        self._app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self._on_text))
        # Callback queries (button presses)
        # v2.1.0: route look-prefixed callbacks to on_look_callback,
        # everything else to the existing voice handler. Order matters
        # in python-telegram-bot: first matching handler wins.
        from telegram.ext import CallbackQueryHandler
        self._app.add_handler(
            CallbackQueryHandler(on_look_callback, pattern=r"^look_")
        )
        self._app.add_handler(
            CallbackQueryHandler(on_journal_callback, pattern=r"^journal_")
        )
        self._app.add_handler(
            CallbackQueryHandler(self._on_persona_callback, pattern=r"^persona_set:")
        )
        self._app.add_handler(CallbackQueryHandler(self._on_callback))

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    async def _get_user(self, db: AsyncSession, telegram_id: int) -> User | None:
        stmt = (
            select(User)
            .where(User.telegram_id == telegram_id)
            .options(selectinload(User.twin))
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    async def _send_typing(self, update: Update) -> None:
        """Send 'typing' indicator while we work."""
        try:
            await update.effective_chat.send_action("record_voice")
        except Exception:
            pass

    async def _send_voice_reply(
        self, update: Update, audio_bytes: bytes, caption: str | None = None
    ) -> None:
        """Send a voice message reply. Telegram accepts MP3/OGG Opus."""
        await update.effective_chat.send_voice(
            voice=io.BytesIO(audio_bytes), caption=caption, parse_mode=ParseMode.MARKDOWN
        )

    async def _send_photo_reply(
        self, update: Update, image_bytes: bytes, caption: str | None = None
    ) -> None:
        """Send a generated image as a Telegram photo (compressed automatically).

        Tries Markdown first (so captions render nicely when the LLM produces
        well-formed output). If Telegram rejects the entities (BadRequest on
        unbalanced markdown from LLM-generated text), falls back to plain
        text — the photo is more important than the formatting.
        """
        try:
            await update.effective_chat.send_photo(
                photo=io.BytesIO(image_bytes),
                caption=caption,
                parse_mode=ParseMode.MARKDOWN,
            )
        except BadRequest as e:
            if "can't parse entities" not in str(e).lower() and "parse entities" not in str(e):
                raise
            logger.warning("photo_caption_markdown_failed_fallback_plain", error=str(e))
            await update.effective_chat.send_photo(
                photo=io.BytesIO(image_bytes),
                caption=caption,
            )

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    async def _cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Welcome message for new and returning users."""
        user_tg = update.effective_user
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, user_tg.id)

        if not user or not user.onboarding_completed:
            await update.effective_chat.send_message(
                f"hey {user_tg.first_name}! i don't think we've talked yet.\n\n"
                f"go to {self.settings.api_base_url.replace(':8000', ':3000')}/onboarding "
                f"and set me up. takes a few minutes.",
                parse_mode=ParseMode.MARKDOWN,
            )
            return

        await update.effective_chat.send_message(
            f"hey {user_tg.first_name}, good to hear from you.\n\n"
            f"send me a voice note whenever. /help if you want options.",
        )

    async def _cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.effective_chat.send_message(HELP_TEXT, parse_mode=ParseMode.MARKDOWN)

    async def _cmd_chat(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Start a fresh conversation."""
        user_tg = update.effective_user
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, user_tg.id)
            if not user:
                await update.effective_chat.send_message("Please complete onboarding first.")
                return
            await self.twin.start_new_conversation(db, user)
        await update.effective_chat.send_message("🆕 New conversation started. Send a voice message.")

    async def _cmd_voice(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Show voice picker (curated voices with sample buttons)."""
        voices = self.settings.curated_voices
        # Group by gender for cleaner display
        male = [v for v in voices if v["gender"] == "male"][:6]
        female = [v for v in voices if v["gender"] == "female"][:6]
        # Build buttons: 2 cols
        keyboard = []
        row = []
        for v in male + female:
            row.append(
                InlineKeyboardButton(
                    f"🎙️ {v['name']}",
                    callback_data=f"voice_set:{v['id']}:{v['name']}",
                )
            )
            if len(row) == 2:
                keyboard.append(row)
                row = []
        if row:
            keyboard.append(row)
        keyboard.append(
            [InlineKeyboardButton("🎧 Hear a sample first", callback_data="voice_samples")]
        )
        reply_markup = InlineKeyboardMarkup(keyboard)
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, update.effective_user.id)
            current = user.twin.current_voice_name if user and user.twin else "?"
        await _safe_reply(
            update,
            f"🎙️ *Current voice:* {_md_escape(current)}\n\nPick a new voice:",
            reply_markup=reply_markup,
            parse_mode=ParseMode.MARKDOWN,
        )

    async def _cmd_voices(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Generate a sample for each curated voice and send as a voice message."""
        await update.effective_chat.send_message(
            "🎧 Generating samples... give me a moment."
        )
        sample_text = "Hey, this is what I sound like. Pick me if you like it."
        voices = self.settings.curated_voices
        for v in voices[:8]:  # Cap at 8 to avoid spamming
            try:
                audio = await self.twin.tts.synthesize(
                    text=sample_text, voice_id=v["id"]
                )
                await update.effective_chat.send_voice(
                    voice=io.BytesIO(audio), caption=f"🎙️ {v['name']}"
                )
            except Exception as e:
                logger.warning("voice_sample_failed", voice=v["id"], error=str(e))
        await update.effective_chat.send_message(
            "Use /voice to set your favorite."
        )

    async def _cmd_forget(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Forget the last conversation (and the memories extracted from it)."""
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, update.effective_user.id)
            if not user:
                return
            # Find the last conversation
            stmt = (
                select(Conversation)
                .where(Conversation.user_id == user.id)
                .order_by(Conversation.started_at.desc())
                .limit(1)
            )
            conv = (await db.execute(stmt)).scalar_one_or_none()
            if not conv:
                await update.effective_chat.send_message("Nothing to forget.")
                return
            n = await self.twin.memory.forget_last_conversation(db, user.id, conv.id)
            conv.ended_at = datetime.now(timezone.utc)
            await db.commit()
        await update.effective_chat.send_message(
            f"🧹 Forgotten. {n} memor{'y' if n == 1 else 'ies'} wiped from the last conversation."
        )

    async def _cmd_memory(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Show the user's memories."""
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, update.effective_user.id)
            if not user:
                return
            memories = await self.twin.memory.list_all(db, user.id, limit=30)
        if not memories:
            await update.effective_chat.send_message("I don't remember anything about you yet. Let's talk!")
            return
        lines = [f"🧠 *I remember {len(memories)} things about you:*\n"]
        for m in memories[:30]:
            icon = {"preference": "❤️", "opinion": "💭", "fact": "📌", "person": "👤", "story": "📖", "decision": "✋", "event": "📅"}.get(m.category, "•")
            lines.append(f"{icon} {m.content}")
        await update.effective_chat.send_message("\n".join(lines), parse_mode=ParseMode.MARKDOWN)

    async def _cmd_stats(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Show learning progress."""
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, update.effective_user.id)
            if not user:
                return
            twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()
        rating = f"{twin.avg_user_rating:.1f}⭐" if twin.avg_user_rating else "no ratings yet"
        await update.effective_chat.send_message(
            f"📊 *Your twin's stats*\n\n"
            f"💬 Total messages: {twin.total_messages}\n"
            f"🧠 Memories stored: {twin.memory_count}\n"
            f"⭐ Avg user rating: {rating}\n"
            f"🎙️ Current voice: {twin.current_voice_name}\n",
            parse_mode=ParseMode.MARKDOWN,
        )

    async def _cmd_settings(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Show settings."""
        await update.effective_chat.send_message(
            "⚙️ *Settings*\n\n"
            "/voice — change my voice\n"
            "/memory — see what I remember\n"
            "/forget — wipe last conversation\n"
            "/tasks — background tasks (v4.2)\n"
            "/flows — proactive reminders (v4.2)\n"
            "/goals — life goals (v4.2)\n"
            "/skill_proposals — proposed skills (v4.2)\n"
            "/morning_brief — get today's brief (v4.2)\n\n"
            "_More settings coming soon._",
            parse_mode=ParseMode.MARKDOWN,
        )

    async def _cmd_upgrade(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Pro tier upsell."""
        await update.effective_chat.send_message(
            "✨ *Go Pro*\n\n"
            "• Unlimited messages (free = 20/mo)\n"
            "• All 12 voices (free = 6)\n"
            "• Web search (news, weather, etc.)\n"
            "• Voice switching profiles\n"
            "• Weekly growth reports\n\n"
            "$9.99/mo or $19.99/mo for Plus\n\n"
            "_Payments coming soon. For now, this is free._",
            parse_mode=ParseMode.MARKDOWN,
        )

    async def _cmd_mode(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Persona mode picker (v3.2.0). /mode [default|focused|playful|sincere]

        With no arg, shows the current mode + a button row of the 4 modes.
        With an arg, sets the mode directly. Unknown values fall back to default.
        """
        user_tg = update.effective_user
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, user_tg.id)
            if not user:
                await update.effective_chat.send_message("Please complete onboarding first.")
                return
            twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()

        # If a mode arg was given, set it directly
        if context.args:
            requested = context.args[0].lower()
            if not is_valid_mode(requested):
                # Show the picker so the user can see valid options
                await self._show_mode_picker(update, twin)
                return
            new_mode = normalize_mode(requested)
            twin.persona_mode = new_mode
            twin.persona_mode_changed_at = datetime.now(timezone.utc)
            async with AsyncSessionLocal() as db:
                user2 = await self._get_user(db, user_tg.id)
                twin2 = (await db.execute(select(Twin).where(Twin.user_id == user2.id))).scalar_one()
                twin2.persona_mode = new_mode
                twin2.persona_mode_changed_at = datetime.now(timezone.utc)
                await db.commit()
            await update.effective_chat.send_message(
                f"🎚 Mode set to *{new_mode}*.\n"
                f"_{get_mode_description(new_mode)}_\n\n"
                f"All my replies from now on will be in this tone.",
                parse_mode=ParseMode.MARKDOWN,
            )
            return

        # No arg: show picker
        await self._show_mode_picker(update, twin)

    async def _show_mode_picker(self, update: Update, twin: Twin) -> None:
        """Render the mode picker with the current mode marked."""
        current = normalize_mode(twin.persona_mode)
        modes = list_modes()
        # Build button row: 2 per row
        keyboard = []
        row = []
        for m in modes:
            mode_name = m["mode"]
            marker = "✓ " if mode_name == current else ""
            row.append(
                InlineKeyboardButton(
                    f"{marker}{mode_name}",
                    callback_data=f"mode_set:{mode_name}",
                )
            )
            if len(row) == 2:
                keyboard.append(row)
                row = []
        if row:
            keyboard.append(row)
        reply_markup = InlineKeyboardMarkup(keyboard)
        body = "🎚 *Persona mode*\n\n"
        body += f"Current: *{current}* — _{get_mode_description(current)}_\n\n"
        body += "Pick a mode:\n"
        for m in modes:
            body += f"• *{m['mode']}* — {m['description']}\n"
        body += "\nModes only change my tone, not who I am or what I remember."
        await update.effective_chat.send_message(
            body, reply_markup=reply_markup, parse_mode=ParseMode.MARKDOWN
        )

    # ------------------------------------------------------------------
    # Voice + text handlers
    # ------------------------------------------------------------------
    async def _on_voice(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Main handler: receive voice message, transcribe, generate reply, send audio."""
        user_tg = update.effective_user
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, user_tg.id)
            if not user or not user.onboarding_completed:
                await update.effective_chat.send_message("Please complete onboarding first.")
                return

        await self._send_typing(update)

        # Download the voice file
        voice = update.message.voice or update.message.audio
        if not voice:
            return
        tg_file = await context.bot.get_file(voice.file_id)
        audio_bytes = bytes(await tg_file.download_as_bytearray())

        # Transcribe
        try:
            user_text = await self.transcriber.transcribe_bytes(
                audio_bytes, suffix=".ogg", language="en"
            )
        except Exception as e:
            logger.error("transcription_failed", error=str(e))
            await update.effective_chat.send_message(
                "Sorry, I couldn't understand the audio. Try again?"
            )
            return

        if not user_text.strip():
            await update.effective_chat.send_message("I didn't catch that. Try again?")
            return

        # Process the turn
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, user_tg.id)
            try:
                reply = await self.twin.process_turn(
                    db=db,
                    user=user,
                    user_text=user_text,
                    user_audio_duration_s=voice.duration,
                    is_voice=True,
                )
            except Exception as e:
                logger.error("twin_process_turn_failed", error=str(e))
                await update.effective_chat.send_message(
                    "Something went wrong on my end. Try again in a moment."
                )
                return

        # If the reply includes a generated image, send ONLY the photo. No
        # caption (LLM often hallucinates fake-image ASCII art in its text
        # reply) and no voice note (the voice TTS would read that same
        # hallucinated content). User asked for the image — give them just
        # that.
        if reply.generated_image and reply.generated_image.image_bytes:
            await self._send_photo_reply(
                update,
                reply.generated_image.image_bytes,
                caption=None,
            )
            return

        # Send the voice reply
        try:
            await self._send_voice_reply(
                update, reply.audio, caption=f"_{reply.text}_" if len(reply.text) < 100 else None
            )
        except Exception as e:
            logger.error("voice_send_failed", error=str(e))
            # Fall back to text
            await update.effective_chat.send_message(reply.text)

    async def _on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Text message handler — same flow as voice but skip ASR."""
        user_tg = update.effective_user
        user_text = update.message.text
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, user_tg.id)
            if not user or not user.onboarding_completed:
                await update.effective_chat.send_message("Please complete onboarding first.")
                return

        await self._send_typing(update)
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, user_tg.id)
            try:
                reply = await self.twin.process_turn(
                    db=db,
                    user=user,
                    user_text=user_text,
                    user_audio_duration_s=None,
                    is_voice=False,
                )
            except Exception as e:
                logger.error("twin_process_turn_failed", error=str(e))
                await update.effective_chat.send_message("Something went wrong. Try again.")
                return

        # If the reply includes a generated image, send ONLY the photo. No
        # caption, no voice — same reasoning as the voice handler.
        if reply.generated_image and reply.generated_image.image_bytes:
            await self._send_photo_reply(
                update,
                reply.generated_image.image_bytes,
                caption=None,
            )
            return

        try:
            await self._send_voice_reply(update, reply.audio, caption=f"_{reply.text}_" if len(reply.text) < 100 else None)
        except Exception:
            await update.effective_chat.send_message(reply.text)

    async def _on_photo(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Photo handler — analyze the image, reply with text/voice AND quote the description.

        User flow:
            1. User sends a photo (optionally with a caption)
            2. We download the largest version
            3. We send it to MiniMax VLM for understanding
            4. We feed the description into the twin's context
            5. We reply with a text message describing what the twin saw
            6. (Optional future: voice reply for the photo reaction)
        """
        user_tg = update.effective_user
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, user_tg.id)
            if not user or not user.onboarding_completed:
                await update.effective_chat.send_message("Please complete onboarding first.")
                return

        # Telegram sends photos in multiple sizes. Take the largest.
        photos = update.message.photo
        if not photos:
            return
        largest = photos[-1]  # Last is largest

        try:
            tg_file = await context.bot.get_file(largest.file_id)
            image_bytes = bytes(await tg_file.download_as_bytearray())
        except Exception as e:
            logger.error("photo_download_failed", error=str(e))
            await update.effective_chat.send_message("Couldn't download your photo. Try again?")
            return

        caption = update.message.caption or ""
        await self._send_typing(update)
        await update.effective_chat.send_action("typing")  # Different action — text not voice

        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, user_tg.id)
            try:
                reply = await self.twin.process_turn(
                    db=db,
                    user=user,
                    user_text=caption or "What do you see?",
                    user_audio_duration_s=None,
                    is_voice=False,
                    user_image_bytes=image_bytes,
                    user_image_mime="image/jpeg",
                )
            except Exception as e:
                logger.error("twin_process_turn_photo_failed", error=str(e))
                await update.effective_chat.send_message(
                    "I couldn't process that photo. Try sending it again?"
                )
                return

        # Reply with a TEXT message (not voice) for photo reactions — natural fit
        # and avoids TTS cost. Voice mode is opt-in via /voice (future).
        try:
            await update.effective_chat.send_message(reply.text)
        except Exception as e:
            logger.error("photo_reply_text_failed", error=str(e))
            # Last resort fallback
            await update.effective_chat.send_message(
                "I saw the photo but couldn't reply. Try again?"
            )

    async def _cmd_image(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Explicit image generation command: /image <description>

        Example: /image a sunset over the ocean
        """
        user_tg = update.effective_user
        # Get the description from the command args
        description = " ".join(context.args) if context.args else ""
        if not description:
            await update.effective_chat.send_message(
                "🎨 *Image generation*\n\n"
                "Usage: `/image <what to draw>`\n\n"
                "Examples:\n"
                "• `/image a sunset over the ocean`\n"
                "• `/image a coffee shop on a rainy day`\n"
                "• `/image a corgi wearing a tiny hat`\n\n"
                "Or just say \"send me a picture of...\" in a regular message.",
                parse_mode=ParseMode.MARKDOWN,
            )
            return

        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, user_tg.id)
            if not user or not user.onboarding_completed:
                await update.effective_chat.send_message("Please complete onboarding first.")
                return

        # Show we're working (image gen takes 5-15s)
        await update.effective_chat.send_action("upload_photo")

        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, user_tg.id)
            try:
                reply = await self.twin.process_turn(
                    db=db,
                    user=user,
                    user_text=description,
                    user_audio_duration_s=None,
                    is_voice=False,
                )
            except Exception as e:
                logger.error("twin_process_turn_image_cmd_failed", error=str(e))
                await update.effective_chat.send_message(
                    "Image generation failed. Try again in a moment?"
                )
                return

        if not reply.generated_image:
            await update.effective_chat.send_message(
                "Sorry, I couldn't generate an image right now. Try a different description?"
            )
            return

        # Send the generated image
        try:
            await self._send_photo_reply(
                update,
                reply.generated_image.image_bytes,
                caption=(
                    f"🎨 _{description}_\n\n"
                    f"_{reply.generated_image.aspect_ratio} · {reply.generated_image.duration_ms}ms_"
                ),
            )
        except Exception as e:
            logger.error("image_send_failed", error=str(e))
            await update.effective_chat.send_message(
                "I generated the image but couldn't send it. Try again?"
            )

    async def _cmd_persona(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Switch the twin to a curated persona preset.

        Usage:
            /persona              -> show picker with all presets
            /persona spider-man   -> switch to Spider-Man persona + voice
            /persona default      -> reset to your original persona
        """
        from app.services.persona_presets import get_preset, list_presets

        user_tg = update.effective_user
        logger.info(
            "persona_command_received",
            user_id=user_tg.id if user_tg else None,
            chat_id=update.effective_chat.id if update.effective_chat else None,
            args=context.args or [],
        )

        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, user_tg.id)
            if not user or not user.twin:
                await update.effective_chat.send_message(
                    "Finish onboarding first to use personas."
                )
                return

            # If no args, show the picker
            args = context.args or []
            if not args:
                presets = list_presets()
                lines = ["*Pick a persona:*\n"]
                # Curated list: skip 'default' in the picker (user already knows how to reset)
                buttons = []
                row: list = []
                for p in presets:
                    if p["slug"] == "default":
                        continue
                    lines.append(
                        f"• /persona `{p['slug']}` — *{p['name']}*: {p['summary']}"
                    )
                    row.append(
                        InlineKeyboardButton(
                            p["name"],
                            callback_data=f"persona_set:{p['slug']}",
                        )
                    )
                    if len(row) == 2:
                        buttons.append(row)
                        row = []
                if row:
                    buttons.append(row)
                buttons.append(
                    [InlineKeyboardButton("↩ Reset to default", callback_data="persona_set:default")]
                )
                await update.effective_chat.send_message(
                    "\n".join(lines) + "\n\n_Tap a button or type the slug._",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=InlineKeyboardMarkup(buttons),
                )
                return

            # Switch to the requested preset
            slug = args[0].lower().strip()
            preset = get_preset(slug)
            if preset is None:
                available = ", ".join(p["slug"] for p in list_presets() if p["slug"] != "default")
                await update.effective_chat.send_message(
                    f"Unknown persona '{slug}'.\n\nAvailable: {available}"
                )
                return

            await self._apply_persona_preset(user, preset, db)
            voice_note = ""
            if preset["voice_hint"]:
                voice_note = f"\n🎙 Voice set to *{preset['voice_hint']}*"
            await update.effective_chat.send_message(
                f"Switched to *{preset['name']}*. Talk to me.{voice_note}",
                parse_mode=ParseMode.MARKDOWN,
            )

    async def _apply_persona_preset(self, user, preset: dict, db: AsyncSession) -> None:
        """Apply a persona preset to the user's twin and persist."""
        if preset["persona_prompt"] is not None:
            user.twin.persona_prompt = preset["persona_prompt"]
        user.twin.persona_summary = preset["summary"]
        if preset["voice_hint"]:
            from app.services.tts import get_tts
            tts = get_tts()
            provider = tts.provider
            if provider == "minimax":
                user.twin.minimax_voice_id = preset["voice_hint"]
                user.twin.minimax_voice_name = preset["voice_hint"]
            elif provider == "piper":
                user.twin.piper_voice_id = preset["voice_hint"]
                user.twin.piper_voice_name = preset["voice_hint"]
            user.twin.current_voice_id = preset["voice_hint"]
            user.twin.current_voice_name = preset["voice_hint"]
        await db.commit()

    async def _on_persona_callback(self, update, context) -> None:
        """Handle inline-button persona selection from the /persona picker."""
        from app.services.persona_presets import get_preset
        query = update.callback_query
        await query.answer()
        data = query.data or ""
        if not data.startswith("persona_set:"):
            return
        slug = data.split(":", 1)[1]
        preset = get_preset(slug)
        if preset is None:
            await query.message.reply_text(f"Unknown persona '{slug}'.")
            return
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, query.from_user.id)
            if not user or not user.twin:
                await query.message.reply_text("Finish onboarding first.")
                return
            await self._apply_persona_preset(user, preset, db)
        voice_note = ""
        if preset["voice_hint"]:
            voice_note = f"\n🎙 Voice set to *{preset['voice_hint']}*"
        await query.edit_message_text(
            f"Switched to *{preset['name']}*. Talk to me.{voice_note}",
            parse_mode=ParseMode.MARKDOWN,
        )

    # ------------------------------------------------------------------
    # Callback queries (button presses)
    # ------------------------------------------------------------------
    async def _on_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        await query.answer()
        data = query.data or ""

        if data.startswith("voice_set:"):
            _, voice_id, voice_name = data.split(":", 2)
            async with AsyncSessionLocal() as db:
                user = await self._get_user(db, update.effective_user.id)
                if not user:
                    return
                twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()
                # Write to the per-provider column based on the active TTS
                # provider. This way switching providers keeps each voice saved.
                from app.services.tts import get_tts
                provider = get_tts().provider
                if provider == "piper":
                    twin.piper_voice_id = voice_id
                    twin.piper_voice_name = voice_name
                elif provider == "minimax":
                    twin.minimax_voice_id = voice_id
                    twin.minimax_voice_name = voice_name
                else:
                    # auto: write to both so either path uses this voice
                    twin.piper_voice_id = voice_id
                    twin.piper_voice_name = voice_name
                    twin.minimax_voice_id = voice_id
                    twin.minimax_voice_name = voice_name
                # Also update legacy column for backward compat
                twin.current_voice_id = voice_id
                twin.current_voice_name = voice_name
                await db.commit()
            # Generate a sample so the user can hear it
            try:
                audio = await self.twin.tts.synthesize(
                    text="Hey, this is my new voice. What do you think?",
                    voice_id=voice_id,
                )
                await query.message.reply_voice(
                    voice=io.BytesIO(audio), caption=f"✅ Voice changed to {voice_name}"
                )
            except Exception as e:
                await query.message.reply_text(f"✅ Voice changed to {voice_name}")

        elif data == "voice_samples":
            await self._cmd_voices(update, context)

        elif data.startswith("mode_set:"):
            # v3.2.0: persona mode picker callback
            _, requested = data.split(":", 1)
            if not is_valid_mode(requested):
                await query.message.reply_text("Unknown mode. Try /mode again.")
                return
            new_mode = normalize_mode(requested)
            async with AsyncSessionLocal() as db:
                user = await self._get_user(db, update.effective_user.id)
                if not user:
                    return
                twin = (await db.execute(
                    select(Twin).where(Twin.user_id == user.id)
                )).scalar_one()
                twin.persona_mode = new_mode
                twin.persona_mode_changed_at = datetime.now(timezone.utc)
                await db.commit()
            await query.message.reply_text(
                f"🎚 Mode set to *{new_mode}*.\n"
                f"_{get_mode_description(new_mode)}_",
                parse_mode=ParseMode.MARKDOWN,
            )


    # ── v4.2.0: tasks, proactive flows, goals, skill proposals, morning brief ──

    async def _cmd_tasks(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """List the user's background tasks (v4.2.0)."""
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, update.effective_user.id)
            if not user or not user.onboarding_completed:
                return
            # Lazy import to avoid circulars
            from app.db.models import Task as TaskModel
            from sqlalchemy import select
            rows = (await db.execute(
                select(TaskModel).where(
                    TaskModel.user_id == user.id
                ).order_by(TaskModel.created_at.desc()).limit(5)
            )).scalars().all()
            if not rows:
                await update.effective_chat.send_message(
                    "📋 No background tasks right now. The butler can run long jobs "
                    "if you ask nicely. (e.g. \"help me plan a trip to Japan\")",
                    parse_mode=ParseMode.MARKDOWN,
                )
                return
            lines = ["📋 *Your background tasks*\n"]
            for t in rows:
                state_emoji = {
                    "pending": "⏳", "running": "🏃", "awaiting_user": "❓",
                    "done": "✅", "failed": "❌", "cancelled": "🚫", "expired": "⏱️",
                }.get(t.state, "❔")
                lines.append(f"{state_emoji} `{t.skill_id}` — {t.state}")
                if t.error:
                    lines.append(f"  _{t.error[:60]}_")
            lines.append("\nUse `/tasks cancel <id>` to cancel one. (Max 1 active at a time.)")
            await update.effective_chat.send_message(
                "\n".join(lines), parse_mode=ParseMode.MARKDOWN
            )

    async def _cmd_flows(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """List active proactive flows (v4.2.0)."""
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, update.effective_user.id)
            if not user or not user.onboarding_completed:
                return
            from app.db.models import ProactiveFlow
            from sqlalchemy import select
            rows = (await db.execute(
                select(ProactiveFlow).where(
                    ProactiveFlow.user_id == user.id,
                    ProactiveFlow.state.notin_(["done", "expired", "cancelled"]),
                ).order_by(ProactiveFlow.created_at.desc()).limit(5)
            )).scalars().all()
            if not rows:
                await update.effective_chat.send_message(
                    "🌊 No active reminders right now. The butler only nudges you "
                    "if you mentioned an event or asked something we couldn't fully answer.",
                    parse_mode=ParseMode.MARKDOWN,
                )
                return
            lines = ["🌊 *Active reminders*\n"]
            for f in rows:
                lines.append(f"• `{f.trigger}` — {f.state} ({f.messages_sent} sent)")
            lines.append("\nUse `/flows pause` to mute all.")
            await update.effective_chat.send_message(
                "\n".join(lines), parse_mode=ParseMode.MARKDOWN
            )

    async def _cmd_goals(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """List active life goals (v4.2.0)."""
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, update.effective_user.id)
            if not user or not user.onboarding_completed:
                return
            from app.db.models import Goal
            from sqlalchemy import select
            rows = (await db.execute(
                select(Goal).where(
                    Goal.user_id == user.id,
                    Goal.state == "active",
                ).order_by(Goal.created_at.desc()).limit(10)
            )).scalars().all()
            if not rows:
                await update.effective_chat.send_message(
                    "🎯 *No goals yet.*\n\n"
                    "If you tell me something like \"I want to run a 5k this year\" "
                    "or \"I want to learn to bake bread\", I'll track it for you.\n\n"
                    "Use `/goals add <title>` to set one. (Optional, butler doesn't snitch.)",
                    parse_mode=ParseMode.MARKDOWN,
                )
                return
            lines = ["🎯 *Your active goals*\n"]
            for g in rows:
                lines.append(f"• {g.title}")
                if g.why_matters:
                    lines.append(f"  _{g.why_matters[:80]}_")
            lines.append("\nAdd: `/goals add <title>`. Done: `/goals done <id>`.")
            await update.effective_chat.send_message(
                "\n".join(lines), parse_mode=ParseMode.MARKDOWN
            )

    async def _cmd_skill_proposals(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """List pending skill proposals (v4.2.0)."""
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, update.effective_user.id)
            if not user or not user.onboarding_completed:
                return
            from app.db.models import SkillProposal
            from sqlalchemy import select
            rows = (await db.execute(
                select(SkillProposal).where(
                    SkillProposal.user_id == user.id,
                    SkillProposal.state == "pending",
                ).order_by(SkillProposal.created_at.desc()).limit(5)
            )).scalars().all()
            if not rows:
                await update.effective_chat.send_message(
                    "💡 No skill proposals right now. If you find yourself asking the "
                    "same thing 3+ times, I'll quietly notice and offer to add a skill.",
                    parse_mode=ParseMode.MARKDOWN,
                )
                return
            lines = ["💡 *Pending skill proposals*\n"]
            for p in rows:
                lines.append(f"• _{p.rationale[:100]}_")
                if p.diff_text:
                    lines.append(f"  (Has changes — review before accepting)")
            lines.append("\nReview at /settings/proposals. Max 3 new skills per month.")
            await update.effective_chat.send_message(
                "\n".join(lines), parse_mode=ParseMode.MARKDOWN
            )

    async def _cmd_morning_brief(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Generate today's morning brief on demand (v4.2.0)."""
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, update.effective_user.id)
            if not user or not user.onboarding_completed:
                return
        # Compose the 3 bullets from the user's data
        from app.db.models import Goal, ProactiveFlow
        from sqlalchemy import select
        from datetime import datetime, timezone
        async with AsyncSessionLocal() as db:
            user = await self._get_user(db, update.effective_user.id)
            goals = (await db.execute(
                select(Goal).where(Goal.user_id == user.id, Goal.state == "active").limit(3)
            )).scalars().all()
            flows = (await db.execute(
                select(ProactiveFlow).where(
                    ProactiveFlow.user_id == user.id,
                    ProactiveFlow.state.in_(["asked", "responded", "skill_triggered"]),
                ).limit(3)
            )).scalars().all()
        # Compose the brief
        bullets = []
        # 1. Plate (goals + flows)
        plate_items = []
        if goals:
            plate_items.append(f"🎯 {goals[0].title}")
        if flows:
            plate_items.append(f"📅 {flows[0].trigger}")
        if not plate_items:
            plate_items = ["Nothing on the calendar today."]
        bullets.append(f"• {plate_items[0]}")
        # 2. Focus (from first goal, or generic)
        if goals and len(goals) > 1:
            bullets.append(f"• Focus: {goals[1].title}")
        else:
            bullets.append("• Focus: a small step counts as a big step today.")
        # 3. Closing
        bullets.append("• You've got this.")
        await update.effective_chat.send_message(
            "🌅 *Your morning brief*\n\n" + "\n".join(bullets),
            parse_mode=ParseMode.MARKDOWN,
        )



# Standalone runner
async def run_bot() -> None:
    """Run the bot standalone (separate from the FastAPI server)."""
    settings = get_settings()
    setup_logging()

    # Build all services
    async with OllamaClient() as llm:
        tts = TTSService()
        search = SearchService()
        persona = PersonaService(llm)
        memory = MemoryService(llm)
        look = LookService()
        twin = TwinService(
            llm=llm, tts=tts, memory=memory, persona=persona, search=search, look=look
        )

        bot = TelegramBot(twin)
        await bot.start()

        # Idle forever (until Ctrl+C)
        try:
            await asyncio.Event().wait()
        except (KeyboardInterrupt, SystemExit):
            pass
        finally:
            await bot.stop()



if __name__ == "__main__":
    asyncio.run(run_bot())
