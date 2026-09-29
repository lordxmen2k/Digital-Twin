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

# Per-persona character alias tables. Each persona maps to a list of
# (slug, {alias: default_context}) entries. Order matters: first alias hit wins.
# Characters can appear in multiple personas — that's fine, photos just live in
# each persona's folder.
CHARACTER_ALIASES_SPIDER_MAN = [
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
    # Iron Man persona characters
    "gwyneth_paltrow": "Gwyneth Paltrow / Pepper Potts",
    "don_cheadle": "Don Cheadle / War Machine / Rhodey",
    "paul_bettany": "Paul Bettany / Vision",
    "james_spader": "James Spader / Ultron",
    "josh_brolin": "Josh Brolin / Thanos",
    # Batman persona characters
    "christian_bale": "Christian Bale / Batman",
    "michael_caine": "Michael Caine / Alfred Pennyworth",
    "heath_ledger": "Heath Ledger / Joker",
    "anne_hathaway": "Anne Hathaway / Catwoman / Selina Kyle",
    "ben_affleck": "Ben Affleck / Batman (DCEU)",
    "robert_pattinson": "Robert Pattinson / Batman (The Batman 2022)",
    "tom_hardy": "Tom Hardy / Bane",
    "heath_ledger_joker": "Heath Ledger as Joker (The Dark Knight)",
    # Wonder Woman persona characters
    "gal_gadot": "Gal Gadot / Wonder Woman / Diana Prince",
    "chris_pine": "Chris Pine / Steve Trevor",
    "connie_nielsen": "Connie Nielsen / Queen Hippolyta",
    "kristen_wiig": "Kristen Wiig / Cheetah / Barbara Minerva",
    "robin_wright": "Robin Wright / Antiope",
    # Doctor Who persona characters
    "jodie_whittaker": "Jodie Whittaker / The Doctor (13th)",
    "david_tennant": "David Tennant / The Doctor (10th)",
    "matt_smith": "Matt Smith / The Doctor (11th)",
    "peter_capaldi": "Peter Capaldi / The Doctor (12th)",
    "billie_piper": "Billie Piper / Rose Tyler",
    "sacha_dhawan": "Sacha Dhawan / The Master",
    "david_tennant_meta": "David Tennant (variant)",
    # Gandalf / Lord of the Rings characters
    "ian_mckellen": "Ian McKellen / Gandalf",
    "martin_freeman": "Martin Freeman / Bilbo Baggins",
    "elijah_wood": "Elijah Wood / Frodo Baggins",
    "viggo_mortensen": "Viggo Mortensen / Aragorn",
    "christopher_lee": "Christopher Lee / Saruman",
    "cate_blanchett": "Cate Blanchett / Galadriel",
    "sean_astin": "Sean Astin / Samwise Gamgee",
    "john_rhys_davies": "John Rhys-Davies / Gimli",
    # Jack Sparrow characters
    "johnny_depp": "Johnny Depp / Captain Jack Sparrow",
    "keira_knightley": "Keira Knightley / Elizabeth Swann",
    "orlando_bloom": "Orlando Bloom / Will Turner",
    "geoffrey_rush": "Geoffrey Rush / Hector Barbossa",
    "kevin_mcnally": "Kevin McNally / Joshamee Gibbs",
    "bill_nighy": "Bill Nighy / Davy Jones",
    "javier_bardem": "Javier Bardem / Captain Salazar",
    "stellan_skarsgard": "Stellan Skarsgård / Captain Teague",
    # Sherlock characters
    "benedict_cumberbatch_sherlock": "Benedict Cumberbatch / Sherlock Holmes (BBC)",
    "martin_freeman_sherlock": "Martin Freeman / Dr. John Watson",
    "mark_gatiss": "Mark Gatiss / Mycroft Holmes",
    "andrew_scott": "Andrew Scott / Jim Moriarty",
    "lara_pulver": "Lara Pulver / Irene Adler",
    "rupert_graves": "Rupert Graves / Inspector Lestrade",
}

# ─────────────────────────────────────────────────────────────────────
# Aliases for OTHER personas (minimal starter set; populate photos later)
# ─────────────────────────────────────────────────────────────────────

CHARACTER_ALIASES_IRON_MAN = [
    ("robert_downey_jr", {
        "iron man": "costume",
        "tony stark": "costume",
        "robert downey": "actor",
        "robert downey jr": "actor",
        "rdj": "actor",
    }),
    ("gwyneth_paltrow", {
        "pepper potts": "costume",  # Pepper in Stark tech
        "pepper": "costume",
        "gwyneth paltrow": "actor",
    }),
    ("jon_favreau", {
        "happy hogan": "costume",
        "happy": "costume",
        "jon favreau": "actor",
    }),
    ("don_cheadle", {
        "war machine": "costume",
        "rhodey": "costume",
        "james rhodes": "costume",
        "don cheadle": "actor",
    }),
    ("paul_bettany", {
        "vision": "costume",
        "paul bettany": "actor",
    }),
    ("james_spader", {
        "ultron": "costume",
        "james spader": "actor",
    }),
    ("josh_brolin", {
        "thanos": "costume",
        "josh brolin": "actor",
    }),
]

CHARACTER_ALIASES_BATMAN = [
    ("christian_bale", {
        "batman": "costume",
        "bruce wayne": "costume",
        "dark knight": "costume",
        "christian bale": "actor",
    }),
    ("michael_caine", {
        "alfred": "costume",  # Alfred always in formal wear
        "alfred pennyworth": "costume",
        "michael caine": "actor",
    }),
    ("heath_ledger", {
        "joker": "costume",
        "heath ledger": "actor",
    }),
    ("anne_hathaway", {
        "catwoman": "costume",
        "selina kyle": "costume",
        "anne hathaway": "actor",
    }),
    ("ben_affleck", {
        "batman ben": "costume",  # disambiguate from "batman" alone
        "bruce wayne ben": "costume",
        "ben affleck": "actor",
    }),
    ("robert_pattinson", {
        "robert pattinson batman": "costume",
        "robert pattinson": "actor",
    }),
    ("tom_hardy", {
        "bane": "costume",
        "tom hardy": "actor",
    }),
    ("heath_ledger_joker", {
        "dark knight joker": "costume",
    }),
]

CHARACTER_ALIASES_WONDER_WOMAN = [
    ("gal_gadot", {
        "wonder woman": "costume",
        "diana prince": "costume",
        "diana": "costume",
        "gal gadot": "actor",
    }),
    ("chris_pine", {
        "steve trevor": "costume",  # pilot uniform
        "chris pine": "actor",
    }),
    ("connie_nielsen", {
        "hippolyta": "costume",
        "queen hippolyta": "costume",
        "connie nielsen": "actor",
    }),
    ("kristen_wiig", {
        "cheetah": "costume",
        "barbara minerva": "costume",
        "kristen wiig": "actor",
    }),
    ("robin_wright", {
        "antiope": "costume",
        "robin wright": "actor",
    }),
]

CHARACTER_ALIASES_DOCTOR_WHO = [
    ("jodie_whittaker", {
        "doctor who": "costume",  # the default modern Doctor
        "the doctor": "costume",
        "doctor": "costume",
        "jodie whittaker": "actor",
    }),
    ("david_tennant", {
        "tenth doctor": "costume",
        "david tennant": "actor",
    }),
    ("matt_smith", {
        "eleventh doctor": "costume",
        "matt smith": "actor",
    }),
    ("peter_capaldi", {
        "twelfth doctor": "costume",
        "peter capaldi": "actor",
    }),
    ("billie_piper", {
        "rose tyler": "costume",
        "rose": "costume",
        "billie piper": "actor",
    }),
    ("david_tennant_meta", {
        "tennant": "costume",
    }),
    ("sacha_dhawan", {
        "the master": "costume",
        "master": "costume",
        "sacha dhawan": "actor",
    }),
]

CHARACTER_ALIASES_GANDALF = [
    ("ian_mckellen", {
        "gandalf": "costume",
        "gandalf the grey": "costume",
        "gandalf the white": "costume",
        "ian mckellen": "actor",
    }),
    ("martin_freeman", {
        "bilbo": "costume",
        "bilbo baggins": "costume",
        "martin freeman": "actor",
    }),
    ("elijah_wood", {
        "frodo": "costume",
        "frodo baggins": "costume",
        "elijah wood": "actor",
    }),
    ("viggo_mortensen", {
        "aragorn": "costume",
        "strider": "costume",
        "viggo mortensen": "actor",
    }),
    ("christopher_lee", {
        "saruman": "costume",
        "saruman the white": "costume",
        "christopher lee": "actor",
    }),
    ("cate_blanchett", {
        "galadriel": "costume",
        "cate blanchett": "actor",
    }),
    ("sean_astin", {
        "samwise": "costume",
        "sam": "costume",
        "sean astin": "actor",
    }),
    ("john_rhys_davies", {
        "gimli": "costume",
        "john rhys-davies": "actor",
    }),
]

CHARACTER_ALIASES_JACK_SPARROW = [
    ("johnny_depp", {
        "jack sparrow": "costume",
        "captain jack sparrow": "costume",
        "jack": "costume",  # context-dependent but OK in this persona
        "johnny depp": "actor",
    }),
    ("keira_knightley", {
        "elizabeth swann": "costume",
        "elizabeth": "costume",
        "keira knightley": "actor",
    }),
    ("orlando_bloom", {
        "will turner": "costume",
        "will": "costume",
        "orlando bloom": "actor",
    }),
    ("geoffrey_rush", {
        "barbossa": "costume",
        "hector barbossa": "costume",
        "geoffrey rush": "actor",
    }),
    ("kevin_mcnally", {
        "gibbs": "costume",
        "joshamee gibbs": "costume",
        "kevin mcnally": "actor",
    }),
    ("bill_nighy", {
        "davy jones": "costume",
        "bill nighy": "actor",
    }),
    ("javier_bardem", {
        "salazar": "costume",
        "captain salazar": "costume",
        "javier bardem": "actor",
    }),
    ("stellan_skarsgard", {
        "teague": "costume",
        "captain teague": "costume",
        "stellan skarsgard": "actor",
    }),
]

CHARACTER_ALIASES_SHERLOCK = [
    ("benedict_cumberbatch_sherlock", {
        "sherlock holmes": "costume",
        "sherlock": "costume",
        "sherlock bbc": "costume",
        "holmes": "costume",
        "benedict cumberbatch": "actor",
    }),
    ("martin_freeman_sherlock", {
        "watson": "costume",  # John Watson in suit
        "john watson": "costume",
        "dr watson": "costume",
        "martin freeman": "actor",
    }),
    ("mark_gatiss", {
        "mycroft": "costume",
        "mycroft holmes": "costume",
        "mark gatiss": "actor",
    }),
    ("andrew_scott", {
        "moriarty": "costume",
        "professor moriarty": "costume",
        "jim moriarty": "costume",
        "andrew scott": "actor",
    }),
    ("lara_pulver", {
        "irene adler": "costume",
        "irene": "costume",
        "lara pulver": "actor",
    }),
    ("rupert_graves", {
        "lestrade": "costume",
        "inspector lestrade": "costume",
        "rupert graves": "actor",
    }),
]

# Top-level dispatch
PERSONA_CHARACTERS: dict[str, list] = {
    "spider-man": CHARACTER_ALIASES_SPIDER_MAN,
    "iron-man": CHARACTER_ALIASES_IRON_MAN,
    "batman": CHARACTER_ALIASES_BATMAN,
    "wonder-woman": CHARACTER_ALIASES_WONDER_WOMAN,
    "doctor-who": CHARACTER_ALIASES_DOCTOR_WHO,
    "gandalf": CHARACTER_ALIASES_GANDALF,
    "jack-sparrow": CHARACTER_ALIASES_JACK_SPARROW,
    "sherlock": CHARACTER_ALIASES_SHERLOCK,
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


def find_character(
    user_text: str, persona_slug: str = "spider-man"
) -> Optional[tuple[str, str]]:
    """Return (slug, default_context) for the first matching alias, or None.

    Looks up aliases for the given persona only. The persona determines which
    characters are recognized (e.g. asking for "Iron Man" in the Batman
    persona won't match).

    default_context is "costume" or "actor" — picked per alias (e.g.
    "Iron Man" -> ("robert_downey_jr", "costume"), "Tom Holland" ->
    ("tom_holland", "actor")). The bot may then override this with
    `apply_context_override` if the user explicitly said "in street clothes"
    or "in costume".
    """
    text = _normalize(user_text)
    aliases = PERSONA_CHARACTERS.get(persona_slug, [])
    for slug, alias_map in aliases:
        for alias, ctx in alias_map.items():
            pattern = r"\b" + re.escape(alias) + r"\b"
            if re.search(pattern, text):
                return slug, ctx
    return None


def character_display(slug: str) -> str:
    """Human-readable label for a character slug, e.g. 'Tom Holland / Spider-Man'."""
    return CHARACTER_DISPLAY.get(slug, slug.replace("_", " ").title())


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
