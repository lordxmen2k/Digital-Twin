"""Telegram bot handlers for the Look feature (v2.1.0).

This module isolates the look-related bot logic from bot.py to keep
that file focused on the main turn flow. The handler functions are
called from bot.py's `_cmd_look` (slash command) and the
CallbackQueryHandler (inline button presses).

Flows covered:

1. /look — show the current canonical, with buttons:
   - "Regenerate" → triggers generate_grid + sends 4 candidates
   - "Clear look" → wipes the canonical (image gen falls back to v1.2)

2. look_pick:<asset_id> — user picked candidate A/B/C/D from a 4-grid

3. look_regen — generate a new 4-candidate grid (subject to 5/day cap)

4. look_clear — confirm-and-clear the canonical

5. look_clear_confirm — yes, actually clear

6. look_skip — onboarding Step 6 skip (handled in onboarding flow)

7. look_onboard:<attribute>:<value> — onboarding Step 6 picker
"""
from __future__ import annotations

import io
from typing import Any

import structlog
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Twin, User
from app.db.session import AsyncSessionLocal
from app.services.look import (
    AGE_RANGE_OPTIONS,
    GENDER_PRESENTATION_OPTIONS,
    LookPickAttributes,
    LookRateLimitedError,
    LookService,
    STYLE_VIBE_OPTIONS,
    get_look_service,
)

logger = structlog.get_logger(__name__)


# Look picker labels for the onboarding Step 6 keyboard
GENDER_LABELS = {
    "woman": "👩 Woman",
    "man": "👨 Man",
    "non-binary": "🧑 Non-binary",
}
AGE_LABELS = {
    "18-24": "🌱 18-24",
    "25-34": "🌿 25-34",
    "35-44": "🌳 35-44",
    "45-54": "🍂 45-54",
    "55+": "🌲 55+",
}
STYLE_LABELS = {
    "casual and warm": "☕ Casual & warm",
    "polished and professional": "💼 Polished & pro",
    "creative and a little weird": "🎨 Creative & weird",
    "athletic and outdoorsy": "🥾 Athletic & outdoorsy",
    "classic and understated": "🕊️ Classic & understated",
    "bold and expressive": "🔥 Bold & expressive",
}


# ---------------------------------------------------------------------
# /look command
# ---------------------------------------------------------------------
async def cmd_look(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """The /look command. Shows the current canonical look with
    regenerate / clear buttons. If no look is set, jumps to the
    onboarding-style picker.
    """
    user_tg = update.effective_user
    async with AsyncSessionLocal() as db:
        user = await _get_user(db, user_tg.id)
        if not user or not user.onboarding_completed:
            await update.effective_chat.send_message(
                "Please complete onboarding first."
            )
            return
        twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()
        has_look = bool(twin.look_canonical_path)

    if has_look:
        # Show the current canonical + buttons
        async with AsyncSessionLocal() as db:
            user = await _get_user(db, user_tg.id)
            look = get_look_service()
            ref_bytes = await look.get_reference_bytes(db, user)
            twin = (await db.execute(select(Twin).where(Twin.user_id == user.id))).scalar_one()

        if ref_bytes:
            keyboard = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            "🎨 Regenerate look", callback_data="look_regen"
                        ),
                    ],
                    [
                        InlineKeyboardButton(
                            "🗑️ Clear look (back to no-visual)",
                            callback_data="look_clear",
                        ),
                    ],
                ]
            )
            await update.effective_chat.send_photo(
                photo=io.BytesIO(ref_bytes),
                caption=(
                    f"🎨 *Your twin's look*\n\n"
                    f"_{twin.look_style_prompt or 'No style prompt recorded.'}_\n\n"
                    f"_Chosen: {twin.look_chosen_at.strftime('%Y-%m-%d') if twin.look_chosen_at else '?'}_\n"
                    f"_AI-generated image — not a real person._"
                ),
                parse_mode="Markdown",
                reply_markup=keyboard,
            )
        else:
            # Twin says it has a look but the file is missing — auto-clear
            await update.effective_chat.send_message(
                "⚠️ Your look file is missing on disk. Sending you to the picker."
            )
            await _send_picker_message(update, context, stage="gender")
    else:
        # No look yet — send the picker
        await _send_picker_message(update, context, stage="gender")


# ---------------------------------------------------------------------
# Onboarding Step 6 — the picker flow
# ---------------------------------------------------------------------
async def _send_picker_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE, stage: str
) -> None:
    """Send the picker keyboard for the current stage of the look flow.

    `stage` is one of: 'gender', 'age', 'style', 'preview'.
    """
    context.user_data["look_stage"] = stage
    context.user_data.setdefault("look_pick", {})

    if stage == "gender":
        keyboard = [
            [InlineKeyboardButton(label, callback_data=f"look_onboard:gender:{key}")]
            for key, label in GENDER_LABELS.items()
        ]
        keyboard.append(
            [InlineKeyboardButton("⏭ Skip for now", callback_data="look_skip")]
        )
        text = (
            "🎨 *Step 6: What do I look like?*\n\n"
            "Pick how I present:"
        )
    elif stage == "age":
        keyboard = [
            [InlineKeyboardButton(label, callback_data=f"look_onboard:age:{key}")]
            for key, label in AGE_LABELS.items()
        ]
        keyboard.append(
            [InlineKeyboardButton("⏭ Skip for now", callback_data="look_skip")]
        )
        text = "Pick my age range:"
    elif stage == "style":
        # 2 columns for the 6 options
        keyboard = []
        for i in range(0, len(STYLE_VIBE_OPTIONS), 2):
            row = []
            for j in range(2):
                if i + j < len(STYLE_VIBE_OPTIONS):
                    key = STYLE_VIBE_OPTIONS[i + j]
                    row.append(
                        InlineKeyboardButton(
                            STYLE_LABELS.get(key, key),
                            callback_data=f"look_onboard:style:{key}",
                        )
                    )
            keyboard.append(row)
        keyboard.append(
            [InlineKeyboardButton("⏭ Skip for now", callback_data="look_skip")]
        )
        text = "Pick my style vibe:"
    else:
        # Should never happen
        await update.effective_chat.send_message("Look picker error.")
        return

    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.effective_chat.send_message(
        text, parse_mode="Markdown", reply_markup=reply_markup
    )


async def _send_4_candidate_grid(
    update: Update, context: ContextTypes.DEFAULT_TYPE, user: User
) -> None:
    """Generate a 4-candidate grid and send it as a 2x2 collage + A/B/C/D buttons.

    Implementation note: Telegram doesn't natively support 2x2 collages via
    the bot API. We send 4 separate photos in a media group, then send the
    picker keyboard in a follow-up message.
    """
    look = get_look_service()
    pick: dict[str, Any] = context.user_data.get("look_pick", {})
    if not all(k in pick for k in ("gender_presentation", "age_range", "style_vibe")):
        await update.effective_chat.send_message(
            "Picker state lost. Restart with /look."
        )
        return

    attrs = LookPickAttributes(
        gender_presentation=pick["gender_presentation"],
        age_range=pick["age_range"],
        style_vibe=pick["style_vibe"],
        free_text=pick.get("free_text", ""),
    )

    await update.effective_chat.send_message(
        "🎨 Generating 4 candidate faces... (~10-20s)"
    )

    try:
        async with AsyncSessionLocal() as db:
            user = await _get_user(db, update.effective_user.id)
            grid = await look.generate_grid(db, user, attrs)
    except LookRateLimitedError as e:
        await update.effective_chat.send_message(f"⏳ {e}")
        return
    except Exception as e:
        logger.error("look_grid_failed", error=str(e))
        await update.effective_chat.send_message(
            "⚠️ Couldn't generate the grid. Try /look again in a moment."
        )
        return

    # Send the 4 candidates as a media group
    from telegram import InputMediaPhoto
    media = [
        InputMediaPhoto(
            media=io.BytesIO(c.image_bytes),
            caption=f"Option {chr(ord('A') + i)}" if i == 0 else None,
        )
        for i, c in enumerate(grid.candidates)
    ]
    # Telegram requires all media to have captions or none. We set the
    # caption on the first one and let the rest be captionless.
    try:
        await update.effective_chat.send_media_group(media=media)
    except Exception as e:
        logger.error("look_grid_send_failed", error=str(e))
        await update.effective_chat.send_message(
            "⚠️ Couldn't send the candidates. Try again."
        )
        return

    # Send the picker keyboard
    keyboard = []
    for i, asset_id in enumerate(grid.asset_ids):
        keyboard.append(
            [
                InlineKeyboardButton(
                    f"Pick {chr(ord('A') + i)}",
                    callback_data=f"look_pick:{asset_id}",
                )
            ]
        )
    keyboard.append(
        [InlineKeyboardButton("🎲 Generate new set", callback_data="look_regen")]
    )
    keyboard.append(
        [InlineKeyboardButton("⏭ Skip for now", callback_data="look_skip")]
    )
    await update.effective_chat.send_message(
        "Pick one — or generate a new set. The first one I generate is what the AI thought of; you decide.",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    # Save the asset IDs in user_data so the callback can find them
    context.user_data["look_grid_asset_ids"] = grid.asset_ids


# ---------------------------------------------------------------------
# Callback dispatcher
# ---------------------------------------------------------------------
async def on_look_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Single entry point for all look-related callback queries.

    Routes based on callback_data prefix:
    - look_pick:<asset_id> — user picked a candidate
    - look_regen — generate a new grid
    - look_clear — confirm-then-clear the canonical
    - look_clear_confirm — yes, actually clear
    - look_skip — skip the look setup
    - look_onboard:<attribute>:<value> — onboarding picker step
    """
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    user_tg = update.effective_user

    async with AsyncSessionLocal() as db:
        user = await _get_user(db, user_tg.id)
        if not user:
            return

        if data.startswith("look_pick:"):
            asset_id = data.split(":", 1)[1]
            await _do_select_look(query, user, asset_id)
        elif data == "look_regen":
            await _do_regen(query, context, user)
        elif data == "look_clear":
            await _do_clear_confirm(query)
        elif data == "look_clear_confirm":
            await _do_clear(query, user)
        elif data == "look_skip":
            await query.edit_message_text(
                "👌 No problem. Your twin is voice-only-without-visual for now. "
                "Run /look whenever you want to set one up."
            )
            context.user_data.pop("look_pick", None)
            context.user_data.pop("look_stage", None)
        elif data.startswith("look_onboard:"):
            _, attribute, value = data.split(":", 2)
            await _do_onboard_pick(query, context, user, attribute, value)


async def _do_select_look(query, user: User, asset_id: str) -> None:
    look = get_look_service()
    try:
        async with AsyncSessionLocal() as db:
            user = await _get_user(db, user.id)  # re-fetch in new session
            asset = await look.select_look(db, user, asset_id)
            # Also fetch the bytes for the confirmation photo
            ref_bytes = await look.get_reference_bytes(db, user)
    except Exception as e:
        logger.error("look_select_failed", error=str(e))
        await query.edit_message_text("⚠️ Couldn't save that pick. Try /look again.")
        return

    await query.edit_message_text("✅ Got it. That's my look now.")
    if ref_bytes:
        await query.message.reply_photo(
            photo=io.BytesIO(ref_bytes),
            caption=(
                "🎨 *My new look.*\n\n"
                "_From now on, every picture I send will look like me._\n"
                "_AI-generated image — not a real person._"
            ),
            parse_mode="Markdown",
        )


async def _do_regen(query, context, user: User) -> None:
    await query.edit_message_text("🎲 Generating a new set...")
    # Send the 4-candidate grid as a new message
    chat = query.message.chat
    # Build a fake Update-like object for the helper. Easier: just call
    # the underlying generation + send flow directly.
    look = get_look_service()
    pick: dict[str, Any] = context.user_data.get("look_pick", {})
    if not all(k in pick for k in ("gender_presentation", "age_range", "style_vibe")):
        await chat.send_message(
            "Picker state lost. Restart with /look and pick your attributes again."
        )
        return
    attrs = LookPickAttributes(
        gender_presentation=pick["gender_presentation"],
        age_range=pick["age_range"],
        style_vibe=pick["style_vibe"],
        free_text=pick.get("free_text", ""),
    )
    try:
        async with AsyncSessionLocal() as db:
            user = await _get_user(db, user.id)
            grid = await look.generate_grid(db, user, attrs)
    except LookRateLimitedError as e:
        await chat.send_message(f"⏳ {e}")
        return
    except Exception as e:
        logger.error("look_regen_failed", error=str(e))
        await chat.send_message("⚠️ Couldn't regenerate. Try again in a moment.")
        return

    from telegram import InputMediaPhoto
    media = [
        InputMediaPhoto(
            media=io.BytesIO(c.image_bytes),
            caption=f"Option {chr(ord('A') + i)}" if i == 0 else None,
        )
        for i, c in enumerate(grid.candidates)
    ]
    try:
        await chat.send_media_group(media=media)
    except Exception:
        await chat.send_message("⚠️ Couldn't send the new candidates. Try again.")
        return

    keyboard = []
    for i, asset_id in enumerate(grid.asset_ids):
        keyboard.append(
            [
                InlineKeyboardButton(
                    f"Pick {chr(ord('A') + i)}",
                    callback_data=f"look_pick:{asset_id}",
                )
            ]
        )
    keyboard.append(
        [InlineKeyboardButton("🎲 Generate new set", callback_data="look_regen")]
    )
    await chat.send_message(
        "Pick one:",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def _do_clear_confirm(query) -> None:
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Yes, clear it", callback_data="look_clear_confirm"
                ),
                InlineKeyboardButton("Cancel", callback_data="look_cancel"),
            ]
        ]
    )
    await query.edit_message_text(
        "Clear your look? Image gen will fall back to no-reference "
        "(v1.2 behavior). You can re-pick any time with /look.",
        reply_markup=keyboard,
    )


async def _do_clear(query, user: User) -> None:
    look = get_look_service()
    async with AsyncSessionLocal() as db:
        user = await _get_user(db, user.id)
        await look.clear_look(db, user)
    await query.edit_message_text(
        "👌 Cleared. Your twin has no visual look right now. "
        "Run /look whenever to set one."
    )


async def _do_onboard_pick(
    query, context, user: User, attribute: str, value: str
) -> None:
    """User picked one of the onboarding attributes. Advance to the
    next stage (or generate the grid if all 3 are picked).
    """
    valid_attributes = {"gender", "age", "style"}
    if attribute not in valid_attributes:
        await query.edit_message_text("Unknown pick.")
        return
    context.user_data.setdefault("look_pick", {})[f"look_{attribute}"] = value
    # Map from "look_gender" back to "gender_presentation" for the service
    if attribute == "gender":
        context.user_data["look_pick"]["gender_presentation"] = value
    elif attribute == "age":
        context.user_data["look_pick"]["age_range"] = value
    elif attribute == "style":
        context.user_data["look_pick"]["style_vibe"] = value

    # Decide next stage
    pick = context.user_data["look_pick"]
    if "gender_presentation" not in pick:
        next_stage = "gender"
    elif "age_range" not in pick:
        next_stage = "age"
    elif "style_vibe" not in pick:
        next_stage = "style"
    else:
        # All picked — generate the grid
        # We need a chat object to send to. Edit the current message
        # to "generating..." then send the grid in a follow-up.
        await query.edit_message_text("🎨 Got your picks. Generating 4 faces...")
        await _send_4_candidate_grid_from_query(query, context, user)
        return

    # Send the next stage picker as a new message
    chat = query.message.chat
    await _send_picker_message_in_chat(chat, next_stage, context)


async def _send_picker_message_in_chat(chat, stage: str, context) -> None:
    """Send the picker for the given stage. Variant of _send_picker_message
    that works from a chat (not from an update)."""
    context.user_data["look_stage"] = stage
    if stage == "gender":
        keyboard = [
            [InlineKeyboardButton(label, callback_data=f"look_onboard:gender:{key}")]
            for key, label in GENDER_LABELS.items()
        ]
        text = "Pick how I present:"
    elif stage == "age":
        keyboard = [
            [InlineKeyboardButton(label, callback_data=f"look_onboard:age:{key}")]
            for key, label in AGE_LABELS.items()
        ]
        text = "Pick my age range:"
    elif stage == "style":
        keyboard = []
        for i in range(0, len(STYLE_VIBE_OPTIONS), 2):
            row = []
            for j in range(2):
                if i + j < len(STYLE_VIBE_OPTIONS):
                    key = STYLE_VIBE_OPTIONS[i + j]
                    row.append(
                        InlineKeyboardButton(
                            STYLE_LABELS.get(key, key),
                            callback_data=f"look_onboard:style:{key}",
                        )
                    )
            keyboard.append(row)
        text = "Pick my style vibe:"
    else:
        return
    keyboard.append(
        [InlineKeyboardButton("⏭ Skip for now", callback_data="look_skip")]
    )
    await chat.send_message(
        text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def _send_4_candidate_grid_from_query(query, context, user: User) -> None:
    """Same as _send_4_candidate_grid but works from a query's message
    (no `update.effective_chat`)."""
    look = get_look_service()
    pick: dict[str, Any] = context.user_data.get("look_pick", {})
    if not all(k in pick for k in ("gender_presentation", "age_range", "style_vibe")):
        await query.message.chat.send_message(
            "Picker state lost. Restart with /look."
        )
        return
    attrs = LookPickAttributes(
        gender_presentation=pick["gender_presentation"],
        age_range=pick["age_range"],
        style_vibe=pick["style_vibe"],
        free_text=pick.get("free_text", ""),
    )
    chat = query.message.chat
    try:
        async with AsyncSessionLocal() as db:
            user = await _get_user(db, user.id)
            grid = await look.generate_grid(db, user, attrs)
    except LookRateLimitedError as e:
        await chat.send_message(f"⏳ {e}")
        return
    except Exception as e:
        logger.error("look_grid_in_onboard_failed", error=str(e))
        await chat.send_message("⚠️ Couldn't generate. Try /look again.")
        return

    from telegram import InputMediaPhoto
    media = [
        InputMediaPhoto(
            media=io.BytesIO(c.image_bytes),
            caption=f"Option {chr(ord('A') + i)}" if i == 0 else None,
        )
        for i, c in enumerate(grid.candidates)
    ]
    try:
        await chat.send_media_group(media=media)
    except Exception:
        await chat.send_message("⚠️ Couldn't send candidates. Try again.")
        return

    keyboard = []
    for i, asset_id in enumerate(grid.asset_ids):
        keyboard.append(
            [
                InlineKeyboardButton(
                    f"Pick {chr(ord('A') + i)}",
                    callback_data=f"look_pick:{asset_id}",
                )
            ]
        )
    keyboard.append(
        [InlineKeyboardButton("🎲 Generate new set", callback_data="look_regen")]
    )
    keyboard.append(
        [InlineKeyboardButton("⏭ Skip for now", callback_data="look_skip")]
    )
    await chat.send_message(
        "Pick one — these are 4 faces the AI came up with from your picks. You pick the one that feels right.",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
async def _get_user(db: AsyncSession, telegram_id: int) -> User | None:
    stmt = select(User).where(User.telegram_id == telegram_id)
    return (await db.execute(stmt)).scalar_one_or_none()
