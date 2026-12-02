"""Apply a persona preset's voice to a user's twin.

This goes through the SAME code path the bot's /persona command uses
(``apply_persona_voices``), so the database ends up in exactly the state
the app itself would produce — including setting BOTH provider columns,
which is what keeps the character's gender stable when the cloud voice is
unavailable.

    cd /app/backend && PYTHONPATH=. python3 scripts/apply_persona_voice.py \
        <telegram_id> [slug]

With no slug, the twin's current persona is detected and re-applied.
"""
from __future__ import annotations

import asyncio
import sys

from app.db.models import User
from app.db.session import AsyncSessionLocal
from app.services.persona_presets import detect_persona_slug, get_preset
from app.services.tts import apply_persona_voices
from sqlalchemy import select
from sqlalchemy.orm import selectinload


async def main(telegram_id: int, slug: str | None) -> int:
    async with AsyncSessionLocal() as db:
        # selectinload: the twin relationship is lazy, and touching it in
        # async context raises MissingGreenlet without an eager load.
        result = await db.execute(
            select(User)
            .where(User.telegram_id == telegram_id)
            .options(selectinload(User.twin))
        )
        user = result.scalar_one_or_none()
        if user is None:
            print(f"no user with telegram_id={telegram_id}")
            return 1
        if user.twin is None:
            print("user has no twin")
            return 1

        twin = user.twin
        target = slug or detect_persona_slug(twin.persona_prompt)
        preset = get_preset(target)
        if preset is None:
            print(f"unknown persona preset: {target!r}")
            return 1

        print("before:")
        print(f"  minimax_voice_id = {twin.minimax_voice_id}")
        print(f"  piper_voice_id   = {twin.piper_voice_id}")
        print(f"  current_voice_id = {twin.current_voice_id}")

        apply_persona_voices(
            twin,
            minimax_voice_id=preset.get("voice_hint"),
            piper_voice_id=preset.get("piper_voice_hint"),
        )
        await db.commit()

        print(f"applied persona '{target}' ({preset['name']}):")
        print(f"  minimax_voice_id = {twin.minimax_voice_id}")
        print(f"  piper_voice_id   = {twin.piper_voice_id}")
        print(f"  current_voice_id = {twin.current_voice_id}")
        return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        raise SystemExit(2)
    tg = int(sys.argv[1])
    slug = sys.argv[2] if len(sys.argv) > 2 else None
    raise SystemExit(asyncio.run(main(tg, slug)))
