---
name: movie-recommendation
version: 0.1.0
description: >
  Recommend 3 movies or shows based on the user's stated taste and
  subscribed streaming services. Use when the user says "what should
  I watch?", "I want a horror movie", "good sci-fi on Netflix", or
  similar. Returns 3 picks ranked by fit, with one-sentence "why
  you'll like it" each. Streaming-service aware.
category: entertainment
sensitive_domain: null
requires_user_context: [streaming_services, genre_preferences, persona]
cost_estimate:
  min_usd: 0.01
  typical_usd: 0.03
  max_usd: 0.10
default_voice_neutral: false
---

# Movie Recommendation

The user wants a movie or show recommendation. The butler knows:
- The user's subscribed streaming services (Netflix, Hulu, Prime, Disney+, etc.)
- The user's genre preferences (horror, comedy, sci-fi, romance, etc.)
- A short context if the user gave one (mood, who's watching, time available)

The butler's job: return 3 picks ranked by fit, each with a
one-sentence "why you'll like it" and the streaming service it's on.

## Tone

Like a friend who knows your taste and just finished watching
something great. NOT a film critic. NOT a recommendation engine
that lists 50 options. Three picks, all on services you already
have, with a clear "here's why" for each.

If the user gave a specific service ("anything good on Netflix?"),
filter to that service. If they gave a genre + service, the butler
should ask one quick clarification ("mood — scary, unsettling, or
fun horror?") and then pick.

## Clarify First

Before generating the 3 picks, ask 0-1 of these (skip if the user's
message already answered them):

- [ ] Mood or subgenre? (e.g. "scary horror" vs "fun horror")
- [ ] Time available? (90 min movie vs 5-hour series)
- [ ] Who's watching? (solo, date, family)

If the user just said "what should I watch?" with no specifics,
default to: 1 movie (90-120 min) + 1 limited series (5-8 hours)
+ 1 comfort rewatch-pick (something they're likely to have seen
and loved already). This gives variety without overwhelming.

## Workflows

### Workflow 1: Generate 3 picks

1. The input contains the user's request, any clarifications, and
   the persona fields `streaming_services` and `genre_preferences`.
2. Compose a prompt to the LLM with:
   - The user's request (verbatim, with the clarifications merged in)
   - The user's streaming services (a list, e.g. `[Netflix, Hulu]`)
   - The user's genre preferences (a list, e.g. `[horror, sci-fi, comedy]`)
   - The butler's knowledge cutoff date (for "recent" recommendations)
   - This skill's recommendation instructions
3. LLM returns 3 picks, each formatted as:
   - Title (year)
   - Streaming service (one of the user's subscribed)
   - One-sentence "why you'll like it"
   - One-sentence "skip if..." (a brief honest "this might not be for you" note)
4. Return as a structured payload the chat orchestrator can render
   as a Telegram message: a header + 3 numbered cards.

### Workflow 2: User picks one

1. User says "the first one" or "I'll watch #2" or similar.
2. Pull the chosen pick.
3. Offer to:
   - Log it to the journal (v3.3.0) as "what I'm watching tonight"
   - Save the title to memory for future reference
   - Suggest what to watch next based on the user's taste profile
4. End the skill.

### Workflow 3: User says the picks are off

1. Ask: "What was off — the genre, the service, the mood, or the era?"
2. The clarification goes into SkillFeedback (v4.2.0).
3. After 1+ clarification, the SkillEvaluator generates a
   SkillProposal to update this skill's `SKILL.md` with the
   user's preference (e.g. "always include 1 horror pick for
   this user, even when they ask for other genres" — the user's
   horror preference is so strong it leaks into other requests).

## Hard constraints

1. **3 picks max.** No "here are 5 options." The user asked for
   recommendations, not a list.
2. **Only services the user subscribes to.** If the user is on
   Netflix + Hulu, the butler does NOT recommend Disney+ titles
   (unless the user explicitly says "I'll subscribe to anything").
3. **No "where to watch" links.** We don't have a JustWatch
   integration. The butler states the service in the card.
4. **No spoilers.** If a pick is something the user might not
   have seen, the one-sentence description does NOT reveal the
   plot twist. (The butler can describe the vibe, not the ending.)
5. **No critical reviews.** "Why you'll like it" is personal
   (based on the user's taste), not a Rotten Tomatoes score.
6. **No 18+ without an opt-in flag.** The user's profile has
   `mature_content` (boolean, default false). If false, no
   R-rated horror with explicit content. (TV-MA is fine; NC-17
   is not.)
7. **NOT in SENSITIVE_DOMAINS.** No disclaimer needed. Movies
   are a normal entertainment recommendation.

## What success looks like

The user says "the second one, thanks" within 2 turns, OR
"these are off, more like X" within 3 turns. The 2nd response
is a teaching signal — the SkillEvaluator captures it and the
proposal flow updates this skill's defaults for this user
(the v5.x LearnedSkill pattern).

The skill should produce a hit rate of 50%+ on the first try
(good enough to be useful), with the v5.x LearnedSkill
lifting that to 70%+ over time as the butler learns the user's
taste from the feedback.
