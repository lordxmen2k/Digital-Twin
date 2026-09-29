"""Test multi-persona routing."""
from app.services.reference_photos import find_character, apply_context_override
from app.services.persona_presets import detect_persona_slug

CASES = [
    # (persona_slug, request, expected_char_slug or None)
    # Spider-Man persona (MCU characters)
    ("spider-man", "send me a picture of iron man", "robert_downey_jr"),
    ("spider-man", "draw aunt may", "marisa_tomei"),
    ("spider-man", "send me a picture of spider-man", "tom_holland"),
    # Iron-Man persona (Tony Stark + friends)
    ("iron-man", "send me a picture of pepper", "gwyneth_paltrow"),
    ("iron-man", "draw rhodey", "don_cheadle"),
    ("iron-man", "send me a picture of vision", "paul_bettany"),
    ("iron-man", "send me a picture of thanos", "josh_brolin"),
    # Batman persona
    ("batman", "send me a picture of alfred", "michael_caine"),
    ("batman", "draw joker", "heath_ledger"),
    ("batman", "send me a picture of catwoman", "anne_hathaway"),
    ("batman", "send me a picture of bane", "tom_hardy"),
    # Wonder Woman persona
    ("wonder-woman", "send me a picture of steve trevor", "chris_pine"),
    ("wonder-woman", "draw cheetah", "kristen_wiig"),
    # Doctor Who persona
    ("doctor-who", "send me a picture of rose tyler", "billie_piper"),
    ("doctor-who", "draw the master", "sacha_dhawan"),
    # Gandalf persona
    ("gandalf", "send me a picture of frodo", "elijah_wood"),
    ("gandalf", "draw gandalf the white", "ian_mckellen"),
    ("gandalf", "send me a picture of aragorn", "viggo_mortensen"),
    ("gandalf", "send me a picture of saruman", "christopher_lee"),
    # Jack Sparrow persona
    ("jack-sparrow", "send me a picture of elizabeth swann", "keira_knightley"),
    ("jack-sparrow", "draw will turner", "orlando_bloom"),
    ("jack-sparrow", "send me a picture of barbossa", "geoffrey_rush"),
    ("jack-sparrow", "send me a picture of davy jones", "bill_nighy"),
    # Sherlock persona
    ("sherlock", "send me a picture of watson", "martin_freeman_sherlock"),
    ("sherlock", "draw moriarty", "andrew_scott"),
    ("sherlock", "send me a picture of irene adler", "lara_pulver"),
    # Cross-persona isolation: Iron-Man alias "iron man" should NOT match in Batman persona
    ("batman", "send me a picture of iron man", None),
    ("batman", "draw aunt may", None),  # Aunt May is spider-man specific
    # Costume context
    ("spider-man", "send me a picture of iron man in street clothes", "robert_downey_jr"),
    ("batman", "send me a picture of joker at a bar", "heath_ledger"),
]

print(f"{'persona':14} {'request':50} {'slug':25} {'pass'}")
print("-" * 110)
ok = 0
for persona, req, exp_slug in CASES:
    match = find_character(req, persona_slug=persona)
    if match is None:
        slug = None
        ctx = None
    else:
        slug, default_ctx = match
        ctx = apply_context_override(req, default_ctx)
    if exp_slug is None:
        passed = slug is None
    else:
        passed = slug == exp_slug
    actual = f"{slug}/{ctx}" if slug else "no-match"
    expected = f"{exp_slug}" if exp_slug else "no-match"
    marker = "PASS" if passed else "FAIL"
    if passed:
        ok += 1
    print(f"{persona:14} {req!r:50} {actual:25} {marker}")

print(f"\n{ok}/{len(CASES)} passed")

# Also test persona detection from prompt
print("\nPersona detection from prompt:")
PROMPT_TESTS = [
    ("You are Peter Parker, aka Spider-Man. A 22-year-old kid from Queens", "spider-man"),
    ("You are Bruce Wayne, aka Batman. Around 40-45 years old", "batman"),
    ("You are Tony Stark, aka Iron Man", "iron-man"),
    ("You are Diana Prince, aka Wonder Woman", "wonder-woman"),
    ("You are The Doctor, a Time Lord from Gallifrey", "doctor-who"),
    ("You are Gandalf the Grey (or Gandalf the White", "gandalf"),
    ("You are Captain Jack Sparrow", "jack-sparrow"),
    ("You are Sherlock Holmes. Consulting detective", "sherlock"),
    ("some random unrelated prompt", "spider-man"),  # fallback
    ("", "spider-man"),
]
ok2 = 0
for prompt, expected in PROMPT_TESTS:
    detected = detect_persona_slug(prompt)
    passed = detected == expected
    if passed:
        ok2 += 1
    marker = "PASS" if passed else "FAIL"
    print(f"  {marker} {prompt[:50]!r:55} -> {detected}")
print(f"\n{ok2}/{len(PROMPT_TESTS)} passed")
