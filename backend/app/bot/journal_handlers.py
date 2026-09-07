"""Telegram bot handlers for the v3.3.0 voice-memo journal.

Commands:
- /journal         — main entry: show last entry + button row
- /journal_browse  — list the last 30 entries
- /journal_settings — show the enable/disable + video hook toggles

The /journal flow with no args:
- If journal is OFF: prompt to enable it
- If journal is ON: show the most recent entry + buttons

The /journal flow with a text arg:
- Create a new text entry with that text

The /journal flow with a voice message (handled in bot.py):
- The user can send a voice memo and the bot saves it as a journal entry
"""
from __future__ import annotations

from datetime import datetime, timezone

import structlog
from sqlalchemy import select
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Twin, User
from app.db.session import AsyncSessionLocal
from app.services import journal as journal_svc

logger = structlog.get_logger(__name__)


MOOD_EMOJI: dict[str, str] = {
    "great": "😊",
    "okay": "🙂",
    "meh": "😐",
    "low": "😔",
    "rough": "😣",
}


async def cmd_journal(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Main /journal entry. No-arg = show last entry. With arg = new entry."""
    user_tg = update.effective_user
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == user_tg.id)
        )).scalar_one_or_none()
        if not user:
            await update.effective_chat.send_message("Please complete onboarding first.")
            return
        twin = (await db.execute(
            select(Twin).where(Twin.user_id == user.id)
        )).scalar_one()

        # If journal is disabled, prompt to enable
        if not twin.journal_enabled:
            await _show_enable_prompt(update, twin)
            return

        # If args were passed, create a new text entry
        if context.args:
            text = " ".join(context.args)
            entry = await journal_svc.create_entry(db, user, text=text)
            if not entry:
                await update.effective_chat.send_message(
                    "Couldn't save the entry. Try /journal_settings to check the toggle."
                )
                return
            await update.effective_chat.send_message(
                f"📓 Saved. ({len(text)} chars)\n"
                f"Use /journal to see it, /journal_browse for all, "
                f"or send a voice memo to add a recording."
            )
            return

        # No args, journal enabled: show the most recent entry
        entries = await journal_svc.list_entries(db, user, limit=1)
        if not entries:
            await _show_empty_prompt(update)
            return
        entry = entries[0]
        await _show_entry(update, entry, twin)


async def cmd_journal_browse(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """List the user's journal entries."""
    user_tg = update.effective_user
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == user_tg.id)
        )).scalar_one_or_none()
        if not user:
            await update.effective_chat.send_message("Please complete onboarding first.")
            return
        if not journal_svc.is_journal_enabled(user):
            await update.effective_chat.send_message(
                "📓 Journal is off. Use /journal to turn it on."
            )
            return
        entries = await journal_svc.list_entries(db, user, limit=30)
    if not entries:
        await update.effective_chat.send_message("📓 No entries yet. Send a voice memo or /journal <text> to start.")
        return
    lines = [f"📓 *{len(entries)} entries* (newest first)\n"]
    for e in entries:
        mood = MOOD_EMOJI.get(e.mood or "", "")
        when = e.created_at.strftime("%b %-d")
        text_preview = (e.text or "").replace("\n", " ")[:60]
        if len(e.text or "") > 60:
            text_preview += "..."
        icon = "🎙" if e.audio_path else "📝"
        marker = " 📌" if e.use_in_next_video else ""
        lines.append(f"{icon} {when} {mood} — {text_preview}{marker}")
    await update.effective_chat.send_message("\n".join(lines), parse_mode=ParseMode.MARKDOWN)


async def cmd_journal_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show the journal enable/disable + video hook toggles."""
    user_tg = update.effective_user
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == user_tg.id)
        )).scalar_one_or_none()
        if not user:
            await update.effective_chat.send_message("Please complete onboarding first.")
            return
        twin = (await db.execute(
            select(Twin).where(Twin.user_id == user.id)
        )).scalar_one()
    enabled_text = "✅ on" if twin.journal_enabled else "❌ off"
    video_text = "✅ on" if twin.journal_in_video else "❌ off"
    keyboard = []
    if twin.journal_enabled:
        keyboard.append([
            InlineKeyboardButton(
                f"Turn journal OFF",
                callback_data="journal_disable",
            )
        ])
        if not twin.journal_in_video:
            keyboard.append([
                InlineKeyboardButton(
                    "Include in next video",
                    callback_data="journal_invideo_on",
                )
            ])
        else:
            keyboard.append([
                InlineKeyboardButton(
                    "Stop including in video",
                    callback_data="journal_invideo_off",
                )
            ])
    else:
        keyboard.append([
            InlineKeyboardButton(
                "Turn journal ON",
                callback_data="journal_enable",
            )
        ])
    reply_markup = InlineKeyboardMarkup(keyboard)
    body = (
        f"📓 *Journal settings*\n\n"
        f"Journal: {enabled_text}\n"
        f"Use in next video: {video_text}\n\n"
        f"⚠️ The journal is private. Entries are never shared with the twin "
        f"or included in the LLM context. The video hook uses your entry's "
        f"text to compose narration ABOUT what you wrote, never a re-reading."
    )
    await update.effective_chat.send_message(body, reply_markup=reply_markup, parse_mode=ParseMode.MARKDOWN)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
async def _show_enable_prompt(update: Update, twin: Twin) -> None:
    keyboard = [[InlineKeyboardButton("Turn journal ON", callback_data="journal_enable")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    body = (
        "📓 *Voice-memo journal*\n\n"
        "A private space for thoughts. Visible only to you. Never shared "
        "with the twin or included in the LLM context automatically.\n\n"
        "Send a voice memo or text after enabling. The journal is **off** "
        "by default — turn it on to use it."
    )
    await update.effective_chat.send_message(body, reply_markup=reply_markup, parse_mode=ParseMode.MARKDOWN)


async def _show_empty_prompt(update: Update) -> None:
    body = (
        "📓 *Empty journal*\n\n"
        "Send a voice memo (any length) or use `/journal <text>` to write "
        "a quick text note. Entries are saved instantly and visible only to you."
    )
    await update.effective_chat.send_message(body, parse_mode=ParseMode.MARKDOWN)


async def _show_entry(update: Update, entry, twin: Twin) -> None:
    when = entry.created_at.strftime("%a %b %-d, %H:%M")
    mood_emoji = MOOD_EMOJI.get(entry.mood or "", "•")
    text = entry.text or "(no text)"
    if len(text) > 500:
        text = text[:497] + "..."
    # Build a button row: if the user can use it in video, add a button
    keyboard = []
    if twin.journal_in_video and not entry.use_in_next_video:
        keyboard.append([
            InlineKeyboardButton(
                "Use in next video",
                callback_data=f"journal_use_video:{entry.id}",
            )
        ])
    elif entry.use_in_next_video:
        keyboard.append([
            InlineKeyboardButton(
                "✓ Marked for next video",
                callback_data="noop",
            )
        ])
    keyboard.append([
        InlineKeyboardButton("Archive", callback_data=f"journal_archive:{entry.id}"),
    ])
    reply_markup = InlineKeyboardMarkup(keyboard)
    body = (
        f"📓 *Latest entry* {mood_emoji}\n"
        f"_{when}_\n\n"
        f"{text}"
    )
    await update.effective_chat.send_message(body, reply_markup=reply_markup, parse_mode=ParseMode.MARKDOWN)


async def on_journal_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle journal_* callback queries."""
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    user_tg = update.effective_user
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == user_tg.id)
        )).scalar_one_or_none()
        if not user:
            return
        twin = (await db.execute(
            select(Twin).where(Twin.user_id == user.id)
        )).scalar_one()

        if data == "journal_enable":
            twin.journal_enabled = True
            await db.commit()
            await query.message.reply_text(
                "📓 Journal ON. Send a voice memo or `/journal <text>` to start.",
                parse_mode=ParseMode.MARKDOWN,
            )
        elif data == "journal_disable":
            twin.journal_enabled = False
            # Also turn off the video hook so a future re-enable doesn't
            # auto-trigger it.
            twin.journal_in_video = False
            await db.commit()
            await query.message.reply_text(
                "📓 Journal OFF. Your existing entries are preserved but hidden. "
                "Use /journal to turn it back on."
            )
        elif data == "journal_invideo_on":
            twin.journal_in_video = True
            await db.commit()
            await query.message.reply_text(
                "📓 Your most recent journal entry will be the next-morning video hook. "
                "The narration is ABOUT the entry, not a re-reading."
            )
        elif data == "journal_invideo_off":
            twin.journal_in_video = False
            # Also clear the use_in_next_video flag on all entries
            entries = (await db.execute(
                select(JournalEntryModel).where(JournalEntryModel.user_id == user.id)
            )).scalars().all()
            for e in entries:
                e.use_in_next_video = False
            await db.commit()
            await query.message.reply_text("📓 Video hook turned off.")
        elif data.startswith("journal_use_video:"):
            entry_id = data.split(":", 1)[1]
            try:
                import uuid
                eid = uuid.UUID(entry_id)
            except ValueError:
                return
            ok = await journal_svc.mark_for_video(db, user, eid)
            if ok:
                await query.message.reply_text("📌 Marked for next video.")
            else:
                await query.message.reply_text("Couldn't mark this entry.")
        elif data.startswith("journal_archive:"):
            entry_id = data.split(":", 1)[1]
            try:
                import uuid
                eid = uuid.UUID(entry_id)
            except ValueError:
                return
            ok = await journal_svc.archive_entry(db, user, eid)
            if ok:
                await query.message.reply_text("🗑 Archived.")
            else:
                await query.message.reply_text("Couldn't archive this entry.")


# Avoid a circular import for the JournalEntry model used in the callback
from app.db.models import JournalEntry as JournalEntryModel  # noqa: E402

# The ParseMode import is needed in the call sites above
from telegram.constants import ParseMode  # noqa: E402
