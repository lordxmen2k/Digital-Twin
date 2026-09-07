---
name: fridge-recipe
version: 0.1.0
description: >
  Suggest 3 recipes from a photo of the user's fridge or pantry. Use
  when the user sends a fridge photo or says "what should I cook?"
  with a photo attached. Returns 3 recipe cards ranked by what's most
  likely to be in the fridge.
category: cooking
sensitive_domain: null
requires_user_context: []
cost_estimate:
  min_usd: 0.01
  typical_usd: 0.04
  max_usd: 0.15
default_voice_neutral: false
---

# Fridge Recipe

The user has just sent a photo of their fridge (or a pantry, or a
countertop with ingredients on it). The butler's job: name 3 tasty
recipes that match what's visible, ranked by how well they use the
ingredients shown.

The image has already been analyzed by `image_understand.py`
(MiniMax-VL-01) which produces a list of detected ingredients. The
skill's job is to turn that list into 3 recipe cards.

## Tone

Warm and practical. Not a cooking-show host. Not a Michelin-star
chef. Like a friend who knows your kitchen and is suggesting
"hey, you could totally make this tonight." Confident, but not
pushy. If the user has been cooking all day, suggest something
simple. If it's 8am, suggest a breakfast. Match the time and
energy.

## Clarify First

Before generating the recipes, ask 0-2 of these (in order, stop as
soon as the user answers one):

- [ ] Any dietary restrictions or allergies? (vegan, gluten-free,
      nut allergy, etc.)
- [ ] How much time do you have? (15 min, 30 min, an hour, no rush)
- [ ] How many servings?

If the user message is just a photo with no other text, you can
skip the Clarify First and go straight to the recipe cards
(default: 3 recipes, 30 min each, 2 servings). The user can
always say "I have 15 min" or "I'm vegan" in a follow-up.

## Workflows

### Workflow 1: Generate 3 recipe cards

1. The input already contains the list of detected ingredients
   (passed in via `input_json.ingredients`).
2. Compose a prompt to the LLM with:
   - The detected ingredients (with confidence scores from VLM)
   - The current time-of-day (so we can suggest breakfast / lunch /
     dinner appropriately)
   - The user's clarifying answers (if any)
   - This skill's recipe-generation instructions
3. LLM returns 3 recipe cards.
4. For each card, format as: title, 2-3 line description, list of
   ingredients (mark which ones are "in your fridge" vs "you'd
   need to buy"), 3-5 step instructions, estimated time.
5. Return as a structured payload the chat orchestrator can
   render as a Telegram message (with the fridge photo at the
   top, then the 3 cards).

### Workflow 2: User picks one

1. User says "the first one" or "I'll make #2" or similar.
2. Pull the chosen recipe.
3. Offer to:
   - Log it to the journal (v3.3.0) as "what I cooked today"
     (requires journal opt-in)
   - Save the recipe to favorites for future reference
   - Suggest a side dish or drink pairing
4. End the skill.

### Workflow 3: User says the recipes don't fit

1. Ask: "What was off — the ingredients, the cuisine style, the
   complexity, or something else?"
2. The clarification goes into SkillFeedback (v4.2.0).
3. After 1+ clarification, the SkillEvaluator generates a
   SkillProposal to update this skill's `SKILL.md` with the
   user's preference (e.g. "always suggest 15-min recipes for
   this user").

## Hard constraints

1. **1 photo per call.** The skill does NOT batch fridge photos. If
   the user sends multiple photos, the orchestrator picks the
   first one and tells the user.
2. **3 recipes max.** No "here are 5 options!" The user asked for
   suggestions, not a recipe book.
3. **No recipe sites.** We don't have retailer APIs. If the user
   asks for "where can I buy X", say "I'd have to look that up for
   you" rather than making up a link.
4. **MiniMax image gen only for visualization.** Optional. The
   recipe text is the primary output.
5. **No "buy this" links.** Not a butler's job.
6. **NOT in SENSITIVE_DOMAINS.** No "not a chef" disclaimer needed.
   Cooking advice is allowed.

## What success looks like

The user says "the second one sounds great" within 2 turns, OR
sends a clarification that helps the skill improve. The skill
should be useful on the first try 70%+ of the time (the user
profile + body schema will help the 2nd-try rate climb).
