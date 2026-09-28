#!/usr/bin/env python3
"""Expand the persona_refs library with 3-5 rotating photos per character.

For each character, downloads from BOTH:
  - Actor Wikipedia page   → saves to <slug>/actor/NN.jpg
  - Character Wikipedia page (e.g. Iron Man, Spider-Man) → saves to <slug>/costume/NN.jpg

This gives the bot rotation variety within each context, so repeated
requests for "Iron Man" don't always send the same armor shot.

Skip lists: filters out tiny images (< 10 KB = broken/icon), wrong
formats (SVG, GIF, TIFF), and generic wiki icons (Commons-logo, etc.).
"""

import json
import re
import shutil
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path
from urllib.parse import quote

USER_AGENT = "DigitalTwinBot/1.0 (personal use; lordxmen2k@gmail.com)"
WIKI_API = "https://en.wikipedia.org"
MIN_BYTES = 10_000  # skip tiny / broken images (icons are usually <5 KB)
MAX_PHOTOS_PER_SLOT = 5

# (slug, actor_page_title, character_page_title)
CHARACTERS = [
    # Existing characters (re-verify / top up)
    ("tom_holland",         "Tom Holland",         "Spider-Man (Marvel Cinematic Universe)"),
    ("zendaya",             "Zendaya",             "MJ (Marvel Cinematic Universe)"),
    ("marisa_tomei",        "Marisa Tomei",        "May Parker (Marvel Cinematic Universe)"),
    ("robert_downey_jr",    "Robert Downey Jr.",   "Iron Man (Marvel Cinematic Universe)"),
    ("chris_evans",         "Chris Evans",         "Captain America (Marvel Cinematic Universe)"),
    ("chris_hemsworth",     "Chris Hemsworth",     "Thor (Marvel Cinematic Universe)"),
    ("scarlett_johansson",  "Scarlett Johansson",  "Black Widow (Marvel Cinematic Universe)"),
    ("mark_ruffalo",        "Mark Ruffalo",        "Hulk (Marvel Cinematic Universe)"),
    ("samuel_l_jackson",    "Samuel L. Jackson",   "Nick Fury"),
    ("jake_gyllenhaal",     "Jake Gyllenhaal",     "Mysterio"),
    ("jacob_batalon",       "Jacob Batalon",       "Ned Leeds"),
    ("jon_favreau",         "Jon Favreau",         "Happy Hogan"),

    # NEW popular MCU characters
    ("chadwick_boseman",    "Chadwick Boseman",    "Black Panther (character)"),
    ("benedict_cumberbatch","Benedict Cumberbatch","Doctor Strange (Marvel Cinematic Universe)"),
    ("elizabeth_olsen",     "Elizabeth Olsen",     "Scarlet Witch"),
    ("tom_hiddleston",      "Tom Hiddleston",      "Loki (Marvel Cinematic Universe)"),
    ("chris_pratt",         "Chris Pratt",         "Star-Lord"),
    ("zoe_saldana",         "Zoe Saldana",         "Gamora"),
    ("karen_gillan",        "Karen Gillan",        "Nebula (Marvel Cinematic Universe)"),
    ("brie_larson",         "Brie Larson",         "Captain Marvel (Marvel Cinematic Universe)"),
    ("jeremy_renner",       "Jeremy Renner",       "Hawkeye (Clint Barton)"),
    ("benedict_wong",       "Benedict Wong",       "Wong (Marvel Cinematic Universe)"),
    ("paul_rudd",           "Paul Rudd",           "Ant-Man (Scott Lang)"),
    ("anthony_mackie",      "Anthony Mackie",      "Sam Wilson (Marvel Cinematic Universe)"),
]

# Image file extensions to accept
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")


def fetch_json(url: str) -> dict | None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except Exception as e:
        print(f"      ! fetch failed {url[:80]}: {e}", file=sys.stderr)
        return None


def get_page_image_urls(wiki_title: str, max_results: int = 15) -> list[str]:
    """Get up to max_results image URLs from a Wikipedia page's images list.

    Uses the action API (not the REST summary) to enumerate all images.
    Filters for jpg/png/webp and skips generic wiki icons.
    """
    api = (
        f"{WIKI_API}/w/api.php?action=query&format=json&prop=images"
        f"&titles={quote(wiki_title)}&imlimit={max_results}"
    )
    data = fetch_json(api)
    if not data:
        return []
    image_titles = []
    for page in data.get("query", {}).get("pages", {}).values():
        for img in page.get("images", []):
            image_titles.append(img.get("title", ""))
    # Resolve each image title to a URL via imageinfo
    urls = []
    for img_title in image_titles:
        title_lower = img_title.lower()
        if not any(title_lower.endswith(ext) for ext in IMAGE_EXT):
            continue
        if any(
            skip in title_lower
            for skip in [
                "commons-logo", "wiki.png", "folded_corner", "replace_this",
                "disambig", "question_book", "edit-clear",
                "wikimedia", "ambox", "shade", "stub",
                "portal.", "/logos/", "icon",
            ]
        ):
            continue
        url = (
            f"{WIKI_API}/w/api.php?action=query&format=json&prop=imageinfo"
            f"&iiprop=url&titles={quote(img_title)}"
        )
        info = fetch_json(url)
        if not info:
            continue
        for p in info.get("query", {}).get("pages", {}).values():
            for ii in p.get("imageinfo", []):
                u = ii.get("url")
                if u:
                    urls.append(u)
    return urls


def get_summary_image_url(wiki_title: str) -> str | None:
    """Get the main infobox image from the REST summary endpoint."""
    url = f"{WIKI_API}/api/rest_v1/page/summary/{quote(wiki_title)}"
    data = fetch_json(url)
    if not data:
        return None
    img = data.get("originalimage") or data.get("thumbnail") or {}
    return img.get("source")


def download(url: str, dest: Path) -> bool:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            dest.write_bytes(resp.read())
        return True
    except Exception as e:
        print(f"      ! download failed: {e}", file=sys.stderr)
        return False


def url_to_ext(url: str) -> str:
    """Pick a sensible extension from the URL (ignoring query strings)."""
    path = url.split("?")[0].split("#")[0].lower()
    for ext in (".png", ".webp", ".jpeg", ".jpg"):
        if path.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    return ".jpg"


def fill_slot(
    base_dir: Path,
    slot: str,         # "actor" or "costume"
    wiki_title: str,
    max_photos: int,
) -> tuple[int, int]:
    """Download up to max_photos images for the (slug, slot) and save as 01.jpg, 02.jpg..."""
    slot_dir = base_dir / slot
    slot_dir.mkdir(parents=True, exist_ok=True)

    existing = sorted(
        list(slot_dir.glob("*.jpg")) + list(slot_dir.glob("*.jpeg"))
        + list(slot_dir.glob("*.png")) + list(slot_dir.glob("*.webp"))
    )
    if len(existing) >= max_photos:
        print(f"      [skip] already has {len(existing)} {slot} photos")
        return (0, 0)

    needed = max_photos - len(existing)
    print(f"      [fetch] {slot} <- '{wiki_title}' (need {needed})")

    # Strategy: summary first (highest quality / most relevant), then all-page list
    candidates: list[str] = []
    summary = get_summary_image_url(wiki_title)
    if summary:
        candidates.append(summary)
    for u in get_page_image_urls(wiki_title, max_results=20):
        if u not in candidates:
            candidates.append(u)
        if len(candidates) >= max_photos * 3:
            break

    if not candidates:
        print(f"      ! no candidates found")
        return (0, 1)

    saved = len(existing)
    skipped = 0
    for url in candidates:
        if saved >= max_photos:
            break
        ext = url_to_ext(url)
        dest = slot_dir / f"{saved + 1:02d}{ext}"
        print(f"        [{saved + 1}/{max_photos}] {url[:75]}...", end=" ", flush=True)
        if download(url, dest):
            if dest.stat().st_size < MIN_BYTES:
                print(f"TOO SMALL ({dest.stat().st_size} B), removed")
                dest.unlink()
                skipped += 1
            else:
                print(f"OK ({dest.stat().st_size // 1024} KB)")
                saved += 1
        else:
            print("FAIL")
            skipped += 1
        time.sleep(0.2)

    return (saved - len(existing), 0)


def main() -> int:
    base = Path("backend/data/persona_refs/spider-man")
    if not base.exists():
        print(f"!! base dir not found: {base.resolve()}")
        return 1
    print(f"[init] base dir: {base.resolve()}")

    ok = 0
    failed = 0

    for slug, actor_page, character_page in CHARACTERS:
        char_dir = base / slug
        char_dir.mkdir(exist_ok=True)
        print(f"\n[{slug}]")

        # Actor photos (from actor Wikipedia page)
        a_ok, a_fail = fill_slot(char_dir, "actor", actor_page, MAX_PHOTOS_PER_SLOT)
        time.sleep(0.3)

        # Costume photos (from character Wikipedia page)
        c_ok, c_fail = fill_slot(char_dir, "costume", character_page, MAX_PHOTOS_PER_SLOT)
        time.sleep(0.3)

        if a_ok + c_ok > 0 or (a_fail == 0 and c_fail == 0):
            ok += 1
        else:
            failed += 1

    print(f"\n[done] characters processed ok={ok} failed={failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
