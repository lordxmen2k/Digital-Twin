#!/usr/bin/env python3
"""Download ONE canonical headshot per MCU actor from Wikipedia.

Used by the bot to serve real actor photos when the user asks for named
characters (e.g. "send me a picture of MJ"). SDXL can't reliably draw
specific actor likenesses, so we use real photos.

Strategy:
- Use Wikipedia REST API `page/summary` endpoint, which returns the
  page's main infobox image (the canonical portrait). This is always
  a headshot, not random page images.
- If summary image missing, try `originalimage`, fall back to `thumbnail`.
- Skip if character already has a photo (idempotent).

Photos are saved to backend/data/persona_refs/spider-man/<slug>/01.jpg.

The Docker backend service bind-mounts backend/data/persona_refs/ so the
photos are visible inside the container at /app/backend/data/persona_refs/.

The user can drop additional photos (02.jpg, 03.jpg, ...) into each
character folder for variety. The bot picks one randomly per request.
"""

import json
import sys
import urllib.request
import urllib.error
from pathlib import Path
from urllib.parse import quote

USER_AGENT = "DigitalTwinBot/1.0 (personal use; lordxmen2k@gmail.com)"
WIKI_API = "https://en.wikipedia.org/api/rest_v1/page/summary"

CHARACTERS = {
    "tom_holland": "Tom Holland",
    "zendaya": "Zendaya",
    "marisa_tomei": "Marisa Tomei",
    "robert_downey_jr": "Robert Downey Jr.",
    "chris_evans": "Chris Evans (actor)",
    "chris_hemsworth": "Chris Hemsworth",
    "scarlett_johansson": "Scarlett Johansson",
    "mark_ruffalo": "Mark Ruffalo",
    "samuel_l_jackson": "Samuel L. Jackson",
    "jon_favreau": "Jon Favreau",
    "jake_gyllenhaal": "Jake Gyllenhaal",
    "jacob_batalon": "Jacob Batalon",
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
    """Return (image_url, detected_extension). Tries originalimage > thumbnail."""
    url = f"{WIKI_API}/{quote(wiki_title)}"
    data = fetch_json(url)
    if not data:
        return None, ".jpg"
    img = data.get("originalimage") or data.get("thumbnail") or {}
    src = img.get("source")
    if not src:
        return None, ".jpg"
    # Detect extension from URL
    path = src.split("?")[0].split("/")[-1].lower()
    ext = ".jpg"
    if path.endswith(".png"):
        ext = ".png"
    elif path.endswith(".webp"):
        ext = ".webp"
    elif path.endswith(".jpeg"):
        ext = ".jpg"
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
    base.mkdir(parents=True, exist_ok=True)
    print(f"[init] target dir: {base.resolve()}")

    ok = 0
    skipped = 0
    failed = 0

    for slug, wiki_title in CHARACTERS.items():
        char_dir = base / slug
        char_dir.mkdir(exist_ok=True)
        dest = char_dir / "01.jpg"

        if dest.exists() and dest.stat().st_size > 5_000:
            print(f"[skip] {slug}: 01.jpg already exists ({dest.stat().st_size // 1024} KB)")
            skipped += 1
            continue

        print(f"[fetch] {slug} <- Wikipedia '{wiki_title}'")
        img_url, ext = get_main_image_url(wiki_title)
        if not img_url:
            print(f"  ! no image found")
            failed += 1
            continue

        # Adjust extension if it's not .jpg
        if ext != ".jpg":
            dest = char_dir / f"01{ext}"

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
