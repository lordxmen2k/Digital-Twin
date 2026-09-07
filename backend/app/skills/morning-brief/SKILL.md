---
name: morning-brief
version: 0.1.0
description: >
  Send a daily 3-bullet morning brief to the user at their configured
  time. Use when the scheduler fires the daily brief trigger, or when
  the user says /morning-brief. Brief covers weather, today's pending
  tasks and goals, and one focus item.
category: lifestyle
sensitive_domain: null
requires_user_context: []
cost_estimate:
  min_usd: 0.005
  typical_usd: 0.01
  max_usd: 0.05
default_voice_neutral: false
---

# Morning Brief

A daily 3-bullet summary delivered at the user's configured time
(default 8am, configurable per-day-of-week in /settings/morning-brief).
The brief is text-only, ≤200 words, no emoji spam. The butler's
voice for this skill is "your friend who already read the news."

The brief is intentionally SHORT. The user is starting their day;
they don't want a wall of text. Three bullets, each one
sentence. Done.

## Tone

Crisp, warm, not bubbly. Like a friend who read the paper
already and is giving you the headlines. No "Good morning! I hope
you have a wonderful day!" energy. Just: weather, what's on
your plate, one thing to focus on.

## Clarify First

This is a recurring skill. The user configures it once. No
per-day Clarify First.

If the user says "/morning-brief" for the first time without
configuration, default to: 8am, all 7 days of the week,
user's local timezone (auto-detected from the Telegram locale
or the user's settings).

## Workflows

### Workflow 1: Daily brief

The brief is generated in 3 steps:

1. **Weather** (one bullet). For the user's city. Use a web
   search via the existing `SearchService` (SearXNG) for
   "[city] weather today". One sentence: "Cool and rainy in
   [city], high 14°C." or similar.
2. **Today's plate** (one bullet). Pull from the user's
   active Goals (v4.2.0), pending Tasks (v4.2.0), and any
   ProactiveFlow events (v4.2.0) for today. One sentence:
   "Wedding in 3 days, the event-outfit skill is ready when
   you are." If nothing is on the plate, say "Nothing on
   the calendar today." (Positive framing, not "you have
   nothing.")
3. **One focus** (one bullet). Pulled from the user's most
   recent journal entry, or the top item in their morning-brief
   priorities (configurable in /settings/morning-brief). One
   sentence: "Your focus today: finish the logo v2 brief."

### Workflow 2: User says "/morning-brief" manually

The same brief, generated on demand. No additional workflow.

## Hard constraints

1. **3 bullets only.** No preamble, no closing. The brief is
   exactly 3 bullets.
2. **≤200 words total.** This is a soft cap; aim for 60-90 words.
3. **Text-only.** No images, no voice. The brief is a Telegram
   text message.
4. **No proactive pings for it.** The morning brief IS the
   scheduled action. It does not ALSO trigger a v3.8.0 ping.
5. **Max 1 brief per day.** Even if the user says "/morning-brief"
   5 times, they get the same brief (cached for the day).
6. **No emoji spam.** Zero emojis, or one at the end max. The
   butler is not a motivational poster.
7. **NOT in SENSITIVE_DOMAINS.** No disclaimer needed.

## What success looks like

The user reads the brief in 10 seconds. They say "thanks" or
"👍" or nothing at all. They don't say "stop sending these."
The brief feels like a useful, calm start to the day.
