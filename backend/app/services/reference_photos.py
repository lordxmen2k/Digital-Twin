"""Reference photo library for named-character image requests.

When the user asks for a named MCU character (e.g. "send me a picture of MJ",
"draw Aunt May"), the bot serves a real photo from the local library instead
of relying on SDXL to draw the face — which it can't do reliably.

Two photo variants per character:
  - <slug>/costume/  → character in iconic costume (e.g. Iron Man armor)
  - <slug>/actor/    → actor in street clothes / press portrait (e.g. RDJ)

Picking which one:
  - If user says "in costume", "in armor", "in suit" → costume/
  - If user says "in street clothes", "casual", "out of costume" → actor/
  - Otherwise the alias determines the default. "Iron Man" defaults to
    costume; "Robert Downey Jr" defaults to actor; "Tony Stark" defaults
    to costume (since it's a character name); "Tom Holland" defaults to
    actor (since it's the real name).
"""

import random
import re
from pathlib import Path
from typing import Optional

REF_PHOTOS_DIR = Path("/app/backend/data/persona_refs")

# Each entry maps slug -> { alias: default_context }
# default_context is "costume" or "actor" — used when the user doesn't
# explicitly say one. Order matters: first alias hit wins.
CHARACTER_ALIASES = [
    # Spider-Man trio (most-requested)
    ("tom_holland", {
        # character name -> costume (Spider-Man in suit)
        "spider-man": "costume",
        "spiderman": "costume",
        # real name -> actor portrait (Tom Holland in street clothes)
        "tom holland": "actor",
        # ambiguous: Peter Parker could be the man or the hero.
        # Default to actor (street clothes) — Peter is the person.
        "peter parker": "actor",
        "parker": "actor",
    }),
    ("zendaya", {
        "zendaya": "actor",
        "zendaya coleman": "actor",
        "mj": "costume",  # MJ in MCU costume = Zendaya as MJ
        "mary jane": "costume",
        "mary jane watson": "costume",
        "your wife": "actor",  # "your wife" implies personal, not character
        "your girlfriend": "actor",
        "your girl": "actor",
    }),
    ("marisa_tomei", {
        "aunt may": "costume",  # Marisa Tomei as Aunt May in MCU
        "marisa tomei": "actor",
    }),
    # Avengers core
    ("robert_downey_jr", {
        "iron man": "costume",  # RDJ in Iron Man armor
        "tony stark": "costume",  # also default to character
        "robert downey": "actor",
        "robert downey jr": "actor",
        "rdj": "actor",
    }),
    ("chris_evans", {
        "captain america": "costume",
        "steve rogers": "costume",
        "chris evans": "actor",
    }),
    ("chris_hemsworth", {
        "thor": "costume",
        "chris hemsworth": "actor",
    }),
    ("scarlett_johansson", {
        "black widow": "costume",
        "natasha romanoff": "costume",
        "natasha": "costume",
        "scarlett johansson": "actor",
    }),
    ("mark_ruffalo", {
        "hulk": "costume",  # Mark Ruffalo as Hulk
        "bruce banner": "costume",
        "mark ruffalo": "actor",
    }),
    # Supporting MCU
    ("samuel_l_jackson", {
        "nick fury": "costume",
        "fury": "costume",
        "samuel l jackson": "actor",
        "samuel l. jackson": "actor",
    }),
    ("jon_favreau", {
        "happy hogan": "costume",
        "happy": "costume",
        "jon favreau": "actor",
    }),
    ("jake_gyllenhaal", {
        "mysterio": "costume",
        "quentin beck": "costume",
        "jake gyllenhaal": "actor",
    }),
    ("jacob_batalon", {
        "ned leeds": "costume",
        "ned": "costume",
        "jacob batalon": "actor",
    }),
    # NEW: Black Panther + Doctor Strange + Scarlet Witch + Loki + Guardians
    ("chadwick_boseman", {
        "black panther": "costume",
        "tchalla": "costume",
        "t'challa": "costume",
        "chadwick boseman": "actor",
    }),
    ("benedict_cumberbatch", {
        "doctor strange": "costume",
        "dr strange": "costume",
        "dr. strange": "costume",
        "stephen strange": "costume",
        "stephen": "costume",
        "benedict cumberbatch": "actor",
    }),
    ("elizabeth_olsen", {
        "scarlet witch": "costume",
        "wanda": "costume",
        "wanda maximoff": "costume",
        "elizabeth olsen": "actor",
    }),
    ("tom_hiddleston", {
        "loki": "costume",
        "tom hiddleston": "actor",
    }),
    ("chris_pratt", {
        "star-lord": "costume",
        "star lord": "costume",
        "peter quill": "costume",
        "chris pratt": "actor",
    }),
    ("zoe_saldana", {
        "gamora": "costume",
        "zoe saldana": "actor",
    }),
    ("karen_gillan", {
        "nebula": "costume",
        "karen gillan": "actor",
    }),
    ("brie_larson", {
        "captain marvel": "costume",
        "carol danvers": "costume",
        "brie larson": "actor",
    }),
    ("jeremy_renner", {
        "hawkeye": "costume",
        "clint barton": "costume",
        "clint": "costume",
        "jeremy renner": "actor",
    }),
    ("benedict_wong", {
        "wong": "costume",
        "benedict wong": "actor",
    }),
    ("paul_rudd", {
        "ant-man": "costume",
        "ant man": "costume",
        "scott lang": "costume",
        "paul rudd": "actor",
    }),
    ("anthony_mackie", {
        "falcon": "costume",
        "sam wilson": "costume",
        "captain america sam": "costume",
        "anthony mackie": "actor",
    }),
]

CHARACTER_DISPLAY = {
    "tom_holland": "Tom Holland / Spider-Man",
    "zendaya": "Zendaya / MJ",
    "marisa_tomei": "Marisa Tomei / Aunt May",
    "robert_downey_jr": "Robert Downey Jr. / Tony Stark / Iron Man",
    "chris_evans": "Chris Evans / Captain America",
    "chris_hemsworth": "Chris Hemsworth / Thor",
    "scarlett_johansson": "Scarlett Johansson / Black Widow",
    "mark_ruffalo": "Mark Ruffalo / Hulk",
    "samuel_l_jackson": "Samuel L. Jackson / Nick Fury",
    "jon_favreau": "Jon Favreau / Happy Hogan",
    "jake_gyllenhaal": "Jake Gyllenhaal / Mysterio",
    "jacob_batalon": "Jacob Batalon / Ned Leeds",
    "chadwick_boseman": "Chadwick Boseman / Black Panther / T'Challa",
    "benedict_cumberbatch": "Benedict Cumberbatch / Doctor Strange",
    "elizabeth_olsen": "Elizabeth Olsen / Scarlet Witch / Wanda Maximoff",
    "tom_hiddleston": "Tom Hiddleston / Loki",
    "chris_pratt": "Chris Pratt / Star-Lord / Peter Quill",
    "zoe_saldana": "Zoe Saldana / Gamora",
    "karen_gillan": "Karen Gillan / Nebula",
    "brie_larson": "Brie Larson / Captain Marvel / Carol Danvers",
    "jeremy_renner": "Jeremy Renner / Hawkeye / Clint Barton",
    "benedict_wong": "Benedict Wong / Wong",
    "paul_rudd": "Paul Rudd / Ant-Man / Scott Lang",
    "anthony_mackie": "Anthony Mackie / Falcon / Sam Wilson",
}


def _normalize(text: str) -> str:
    """Lowercase + strip punctuation, keep apostrophes, hyphens, word chars."""
    return re.sub(r"[^\w\s'-]", " ", text.lower()).strip()


# Override phrases. If user says any of these, override the alias default.
COSTUME_PHRASES = [
    r"\bin (the )?(costume|suit|armor|uniform|outfit)\b",
    r"\b(in suit|in armor|as (a |the )?(spider-?man|iron ?man|captain|thor|hulk|widow|fury))\b",
]
ACTOR_PHRASES = [
    r"\bin street clothes\b",
    r"\b(casually|street clothes|out of costume|out of the suit|no costume|without (the )?(costume|suit|armor))\b",
    r"\b(as (a |the )?person|as himself|as herself|real life|in real life)\b",
    # Informal settings where it doesn't make sense to be in costume
    r"\b(at (a |the )?(bar|coffee shop|cafe|restaurant|party|concert|beach|park|grocery store|store|hotel|home|house))\b",
    # Explicit "in real life" / "without the suit" etc
    r"\b(without (the )?(suit|armor|cape|helmet))\b",
]


def find_character(user_text: str) -> Optional[tuple[str, str]]:
    """Return (slug, default_context) for the first matching alias, or None.

    default_context is "costume" or "actor" — picked per alias (e.g.
    "Iron Man" -> ("robert_downey_jr", "costume"), "Tom Holland" ->
    ("tom_holland", "actor")). The bot may then override this with
    `apply_context_override` if the user explicitly said "in street clothes"
    or "in costume".
    """
    text = _normalize(user_text)
    for slug, alias_map in CHARACTER_ALIASES:
        for alias, ctx in alias_map.items():
            pattern = r"\b" + re.escape(alias) + r"\b"
            if re.search(pattern, text):
                return slug, ctx
    return None


def apply_context_override(
    user_text: str, default_context: str
) -> str:
    """Override the alias default if user explicitly says "in costume" or
    "in street clothes" / "casual". Otherwise returns default_context.
    """
    text = _normalize(user_text)
    for pattern in COSTUME_PHRASES:
        if re.search(pattern, text):
            return "costume"
    for pattern in ACTOR_PHRASES:
        if re.search(pattern, text):
            return "actor"
    return default_context


def load_random_photo(
    slug: str,
    context: str = "costume",
    persona_slug: str = "spider-man",
) -> Optional[tuple[bytes, str]]:
    """Load a random photo for the character from the library.

    Tries `<slug>/<context>/` first, falls back to `<slug>/actor/` if
    context folder is empty (handles missing costume photos gracefully).

    Returns (image_bytes, mime_type) or None if no photos available.
    """
    char_dir = REF_PHOTOS_DIR / persona_slug / slug
    if not char_dir.is_dir():
        return None

    photos: list[Path] = []
    # Try the requested context subfolder first
    ctx_dir = char_dir / context
    if ctx_dir.is_dir():
        for ext in ("*.jpg", "*.jpeg", "*.png", "*.webp"):
            photos.extend(ctx_dir.glob(ext))
    # Fall back to the other context subfolder
    if not photos:
        fallback_ctx = "actor" if context == "costume" else "costume"
        fb_dir = char_dir / fallback_ctx
        if fb_dir.is_dir():
            for ext in ("*.jpg", "*.jpeg", "*.png", "*.webp"):
                photos.extend(fb_dir.glob(ext))
    # Last resort: any image in the character folder
    if not photos:
        for ext in ("*.jpg", "*.jpeg", "*.png", "*.webp"):
            photos.extend(char_dir.glob(ext))
    if not photos:
        return None

    chosen = random.choice(photos)
    mime = "image/jpeg"
    if chosen.suffix.lower() in (".png",):
        mime = "image/png"
    elif chosen.suffix.lower() in (".webp",):
        mime = "image/webp"
    return chosen.read_bytes(), mime
