#!/usr/bin/env python3
"""Restructure persona_refs into costume/ + actor/ subfolders, and download
costume photos from Wikipedia character pages.

Why: when the user asks for "Iron Man", they want the character in armor,
not Robert Downey Jr in a tuxedo at a press event. The bot needs to know
which version of each character to send.

New layout (per character):
  backend/data/persona_refs/spider-man/<slug>/actor/01.jpg    # actor portrait
  backend/data/persona_refs/spider-man/<slug>/costume/01.jpg  # in-costume shot

Strategy:
1. Move existing 01.jpg files into actor/ subfolder
2. For each character, fetch the character Wikipedia page (e.g. Iron Man,
   Spider-Man, Captain America) and pull the first infobox image — usually
   the iconic costume shot — into costume/
3. Idempotent: skips characters that already have a costume/01.jpg
"""

import json
import shutil
import sys
import urllib.request
import urllib.error
from pathlib import Path
from urllib.parse import quote

USER_AGENT = "DigitalTwinBot/1.0 (personal use; lordxmen2k@gmail.com)"
WIKI_API = "https://en.wikipedia.org/api/rest_v1/page/summary"

# (slug, character_wikipedia_title) — character pages, not actor pages.
# These are the MCU versions where possible (Tom Holland's Spider-Man, RDJ's
# Iron Man, etc.). Wikipedia's main character pages typically show the
# character in their iconic MCU costume as the infobox image.
CHARACTER_PAGES = {
    "tom_holland": "Spider-Man (Marvel Cinematic Universe)",
    "zendaya": "MJ (Marvel Cinematic Universe)",
    "marisa_tomei": "May Parker (Marvel Cinematic Universe)",
    "robert_downey_jr": "Iron Man (Marvel Cinematic Universe)",
    "chris_evans": "Captain America (Marvel Cinematic Universe)",
    "chris_hemsworth": "Thor (Marvel Cinematic Universe)",
    "scarlett_johansson": "Black Widow (Marvel Cinematic Universe)",
    "mark_ruffalo": "Hulk (Marvel Cinematic Universe)",
    "samuel_l_jackson": "Nick Fury",
    "jon_favreau": "Happy Hogan",
    "jake_gyllenhaal": "Mysterio",
    "jacob_batalon": "Ned Leeds",
}


def fetch_json(url: str) -> dict | None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read())
    except (urllib.error.HTTPError, urllib.error.URLError, json.JSONDecodeError, TimeoutError) as e:
        print(f"  ! fetch failed: {e}", file=sys.stderr)
        return None


def get_main_image_url(wiki_title: str) -> tuple[str | None, str]:
    url = f"{WIKI_API}/{quote(wiki_title)}"
    data = fetch_json(url)
    if not data:
        return None, ".jpg"
    img = data.get("originalimage") or data.get("thumbnail") or {}
    src = img.get("source")
    if not src:
        return None, ".jpg"
    path = src.split("?")[0].split("/")[-1].lower()
    ext = ".jpg"
    if path.endswith(".png"):
        ext = ".png"
    elif path.endswith(".webp"):
        ext = ".webp"
    return src, ext


def download(url: str, dest: Path) -> bool:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            dest.write_bytes(resp.read())
        return True
    except Exception as e:
        print(f"  ! download failed: {e}", file=sys.stderr)
        return False


def main() -> int:
    base = Path("backend/data/persona_refs/spider-man")
    if not base.exists():
        print(f"!! base dir not found: {base}")
        return 1
    print(f"[init] base dir: {base.resolve()}")

    # Step 1: move any *.jpg in <char>/ directly to <char>/actor/
    moved = 0
    for char_dir in base.iterdir():
        if not char_dir.is_dir():
            continue
        actor_dir = char_dir / "actor"
        for f in char_dir.iterdir():
            if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                actor_dir.mkdir(exist_ok=True)
                dest = actor_dir / f.name
                if dest.exists():
                    continue
                shutil.move(str(f), str(dest))
                print(f"  [move] {char_dir.name}/{f.name} -> actor/{f.name}")
                moved += 1
    print(f"\n[step1] moved {moved} actor photo(s)")

    # Step 2: download costume photos from Wikipedia character pages
    ok = 0
    skipped = 0
    failed = 0

    for slug, wiki_title in CHARACTER_PAGES.items():
        char_dir = base / slug
        if not char_dir.exists():
            print(f"[skip] {slug}: no character folder")
            skipped += 1
            continue
        costume_dir = char_dir / "costume"
        costume_dir.mkdir(exist_ok=True)
        dest = costume_dir / "01.jpg"

        if dest.exists() and dest.stat().st_size > 5_000:
            print(f"[skip] {slug}: costume/01.jpg already exists ({dest.stat().st_size // 1024} KB)")
            skipped += 1
            continue

        print(f"[fetch] {slug} costume <- Wikipedia '{wiki_title}'")
        img_url, ext = get_main_image_url(wiki_title)
        if not img_url:
            print(f"  ! no image found")
            failed += 1
            continue
        if ext != ".jpg":
            dest = costume_dir / f"01{ext}"
        print(f"  url: {img_url[:90]}...", flush=True)
        if download(img_url, dest):
            size_kb = dest.stat().st_size // 1024
            print(f"  OK ({size_kb} KB)")
            ok += 1
        else:
            failed += 1

        import time
        time.sleep(0.5)

    print(f"\n[done] downloaded={ok} skipped={skipped} failed={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
