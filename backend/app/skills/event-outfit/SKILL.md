---
name: event-outfit
version: 0.1.0
description: >
  Suggest 3 outfit options for an upcoming event (wedding, party,
  job interview, etc.). Use when the user mentions an event with a
  date and asks for outfit help, or when the ProactiveFlow for
  user_mentioned_event is in the reminder phase.
category: lifestyle
sensitive_domain: null
requires_user_context: [body_schema, events]
cost_estimate:
  min_usd: 0.01
  typical_usd: 0.04
  max_usd: 0.15
default_voice_neutral: false
---

# Event Outfit

The user has an upcoming event (wedding, party, job interview,
date, etc.) and the butler's job is to suggest 3 outfit options
that match the event, the weather, and the user's body schema
(size, fit preference, favorite pieces). This is the wedding-flow
skill proper.

This skill is the third half of the wedding reminder flow:
ProactiveFlow (3-day reminder) -> event-outfit (this skill) ->
LearnedSkill (preferences from "how did the outfit work out?"
feedback).

## Tone

Warm, practical, a little bit enthusiastic. The butler is
helping the user look great for something they care about, so
this is one of the few times a bit of "yay!" energy is
appropriate. But never gushing. Always grounded in the user's
actual wardrobe and the actual event.

## Clarify First

The first time this skill is invoked, the butler asks 1-2 of
these in order, stopping as soon as the user answers:

- [ ] Got any size / measurements I should know? (top, bottom,
      shoe, preferred fit)
- [ ] Any favorite pieces you'd want to wear?

These are stored in `body_schema` (v4.2.0). On subsequent
invocations, the butler uses the stored schema. The butler
NEVER infers size from photos. The user always tells us.

For the EVENT itself, the butler also asks if the event itself
has any constraints (formal dress code, outdoor, themed, etc.),
if those aren't already in the Event record from the
ProactiveFlow.

## Workflows

### Workflow 1: Suggest 3 outfits

1. The input contains the event details (from ProactiveFlow or
   the user's message) and the body schema (or the user's
   answers to Clarify First).
2. Compose a prompt to the LLM with:
   - Event details (name, date, location, dress code if known)
   - Body schema (top size, bottom size, shoe size, fit pref,
     favorite pieces)
   - Weather forecast for the event date + location
     (use SearXNG if location is set)
   - 3 outfit suggestions, each with:
     - Title (e.g. "Navy suit / white shirt / brown shoes")
     - 1-2 line description of the vibe ("smart but not stiff")
     - List of items (with notes on which to buy vs which the
       user probably has based on the favorite pieces list)
     - Why this outfit works for the event
3. Return as a structured payload. The chat orchestrator
   formats this for Telegram with 3 cards, each ≤150 words.
4. Also generate an optional MiniMax image of each outfit
   (the user can toggle this off in /settings/event-outfit).

### Workflow 2: User picks one

1. User says "the first one" or "I'll wear the suit" or
   similar.
2. Pull the chosen outfit.
3. Offer to:
   - Save it to the Event record (so on the day of, the brief
     can say "today's outfit: the suit you picked")
   - Set a packing reminder 30 min before the event
4. End the skill.

### Workflow 3: User says the outfits don't fit (literally or
figuratively)

1. Ask: "Off in fit (sizing), style (too formal / too casual),
   or color (doesn't match the wedding palette)?"
2. The clarification goes into SkillFeedback (v4.2.0).
3. The SkillEvaluator (v4.2.0) generates a SkillProposal to
   update this skill's SKILL.md with the user's preference.

## Hard constraints

1. **NEVER infer size from a photo.** No CV-based size detection.
   The user always tells us. Period.
2. **3 outfits max.** No "here are 5 options!"
3. **No "buy this" links.** No retailer APIs. The butler
   suggests the user go buy / find the items in their own closet
   or at their favorite shop. (v5.x: optional affiliate links
   with explicit opt-in.)
4. **No "this is your body type" call-outs.** The butler uses
   the body schema, but never says "for your shape" or "for
   your height" in the output. (This is the brand-energy rule.
   The user is the customer, not a fashion problem to solve.)
5. **No body shaming.** Period. If the user asks for an outfit
   the butler thinks is unflattering, the butler says "you
   could try this style, but your usual [style] is also great
   here" - never "you should hide X."
6. **Default voice is "neutral" - no TTS for outfit cards.**
   Reading out outfit descriptions aloud is not useful. (The
   user opts in if they want a brief voice overview.)
7. **No late-night outfit pings.** If the skill fires after
   11pm, it queues for 8am the next day.

## What success looks like

The user wears one of the 3 outfits to the event. After the
event (via the ProactiveFlow post-event ping), the user can say
"the second one worked great" and that's the feedback that
trains the LearnedSkill variant for next time. The skill
should be useful on the first try 60%+ of the time; with
LearnedSkill, 80%+ by the 3rd event of the same type.
