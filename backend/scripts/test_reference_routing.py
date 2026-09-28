"""Verify the costume/actor context routing for named-character requests."""
from app.services.reference_photos import (
    find_character,
    apply_context_override,
    load_random_photo,
)

TESTS = [
    ("send me a picture of iron man", "robert_downey_jr", "costume"),
    ("draw tony stark", "robert_downey_jr", "costume"),
    ("send me a picture of robert downey jr", "robert_downey_jr", "actor"),
    ("send me a picture of iron man in street clothes", "robert_downey_jr", "actor"),
    ("send me a picture of tony stark casually", "robert_downey_jr", "actor"),
    ("show me spider-man", "tom_holland", "costume"),
    ("send me a selfie of spider-man", "tom_holland", "costume"),
    ("send me a picture of tom holland", "tom_holland", "actor"),
    ("send me a picture of peter parker", "tom_holland", "actor"),
    ("draw aunt may", "marisa_tomei", "costume"),
    ("send me a picture of aunt may out of costume", "marisa_tomei", "actor"),
    ("show me a picture of thor", "chris_hemsworth", "costume"),
    ("send me a picture of captain america", "chris_evans", "costume"),
    ("send me a picture of steve rogers", "chris_evans", "costume"),
    ("send me a picture of black widow", "scarlett_johansson", "costume"),
    ("send me a picture of nick fury", "samuel_l_jackson", "costume"),
    ("send me a picture of a flower", None, None),
    ("hello how are you", None, None),
]

print(f"{'request':60} {'slug':18} {'context':10} {'expected':25} {'pass'}")
print("-" * 120)
ok = 0
for req, exp_slug, exp_ctx in TESTS:
    match = find_character(req)
    if match:
        slug, default_ctx = match
        ctx = apply_context_override(req, default_ctx)
    else:
        slug, ctx = None, None
    if exp_slug is None:
        passed = slug is None
        actual = "no-match"
    else:
        passed = (slug == exp_slug) and (ctx == exp_ctx)
        actual = f"{slug}/{ctx}"
    expected = f"{exp_slug}/{exp_ctx}" if exp_slug else "no-match"
    marker = "PASS" if passed else "FAIL"
    if passed:
        ok += 1
    print(f"{req!r:60} {str(slug):18} {ctx or '-':10} {expected:25} {marker}")

print(f"\n{ok}/{len(TESTS)} passed")

# Also verify a costume photo actually loads for each character
print("\nPhoto load checks:")
for slug in ("tom_holland", "robert_downey_jr", "marisa_tomei"):
    for ctx in ("costume", "actor"):
        result = load_random_photo(slug, context=ctx)
        if result:
            print(f"  OK  {slug}/{ctx}: {len(result[0])} bytes, mime={result[1]}")
        else:
            print(f"  --  {slug}/{ctx}: no photo available")
