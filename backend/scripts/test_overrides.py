"""Quick smoke test for the 'at a bar' / informal context overrides."""
from app.services.reference_photos import find_character, apply_context_override

CASES = [
    "send me a picture of black panther at a bar",
    "send me a picture of iron man at a coffee shop",
    "send me a picture of spider-man at home",
    "send me a picture of captain america at a restaurant",
    "send me a picture of hulk at the beach",
    "send me a picture of black panther",           # no modifier → costume
    "send me a picture of iron man",                # no modifier → costume
]
for text in CASES:
    match = find_character(text)
    if match is None:
        print(f"{text!r:65} -> no-match")
        continue
    slug, default_ctx = match
    final_ctx = apply_context_override(text, default_ctx)
    marker = "OK " if final_ctx == "actor" or "at " in text.lower() and final_ctx == "actor" else "?  "
    print(f"{text!r:65} -> {slug:20} default={default_ctx:8} final={final_ctx:8} {marker}")
