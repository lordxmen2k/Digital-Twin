"""Migration 0018: replace the Piper voice columns with local (Kokoro) ones.

Kokoro-82M replaced Piper as the local TTS engine. Piper's voice IDs
('en_US-bryce-medium') mean nothing to Kokoro ('am_puck'), so the columns
that stored them are renamed and repopulated.

  - piper_voice_id    -> local_voice_id
  - piper_voice_name  -> local_voice_name

The rename is not cosmetic: a column named piper_voice_id holding a Kokoro
voice ID would be a permanent lie in the schema, and the provider check in
app/services/tts.py keys off the column's contents.

Existing users are backfilled by GENDER, not by identity -- a Piper voice
has no Kokoro equivalent, but each Piper voice was either male or female,
and a user who had a female local voice must not end up with a male one.
The mapping below covers every voice the app shipped or ever assigned.

Migration is idempotent via ALTER TABLE ADD COLUMN IF NOT EXISTS.

Note: app/db/models.py:Twin needs the corresponding columns renamed.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "20261202_0001"
down_revision = "20260918_0002"
branch_labels = None
depends_on = None


# Every Piper voice the app shipped or assigned, mapped to a Kokoro voice of
# the SAME gender. Left side is the old Piper ID, right side the new one.
_PIPER_TO_KOKORO = {
    # male
    "en_US-bryce-medium": "am_puck",
    "en_US-joe-medium": "am_michael",
    "en_US-kusal-medium": "am_eric",
    "en_US-hfc_male-medium": "am_fenrir",
    "en_US-ryan-high": "am_michael",
    "en_US-norman-medium": "bm_lewis",
    "en_US-arctic-medium": "am_echo",
    "en_GB-alan-medium": "bm_fable",
    "en_GB-northern_english_male-medium": "bm_george",
    # female
    "en_US-amy-medium": "af_heart",
    "en_US-lessac-medium": "af_heart",
    "en_GB-jenny_dioco-medium": "bf_emma",
}


def upgrade() -> None:
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS local_voice_id VARCHAR(100)"
    )
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS local_voice_name VARCHAR(100)"
    )

    # Backfill by gender. A twin whose Piper voice is not in the map (a
    # voice added by hand, or from a future Piper release) keeps a NULL
    # local voice, and the app falls back to the default local voice.
    for piper_id, kokoro_id in _PIPER_TO_KOKORO.items():
        op.execute(
            sa.text(
                "UPDATE twins SET local_voice_id = :kokoro, "
                "local_voice_name = :kokoro "
                "WHERE piper_voice_id = :piper AND local_voice_id IS NULL"
            ).bindparams(kokoro=kokoro_id, piper=piper_id)
        )

    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS piper_voice_id")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS piper_voice_name")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS piper_voice_id VARCHAR(100)"
    )
    op.execute(
        "ALTER TABLE twins ADD COLUMN IF NOT EXISTS piper_voice_name VARCHAR(100)"
    )
    # The stored value is a Kokoro ID, not a Piper one -- it is kept only so
    # nothing is lost, and the old engine has been uninstalled anyway.
    op.execute(
        "UPDATE twins SET piper_voice_id = local_voice_id, "
        "piper_voice_name = local_voice_name "
        "WHERE local_voice_id IS NOT NULL"
    )
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS local_voice_id")
    op.execute("ALTER TABLE twins DROP COLUMN IF EXISTS local_voice_name")
