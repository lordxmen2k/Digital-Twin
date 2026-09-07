# Reservoir Spec v1.0 (v4.3.0)

The reservoir is a **content set, not a code set.** Each entry is
a YAML/JSON spec the butler loads at startup. New entries can be
added without code changes. The SkillEvaluator's proposal flow
(3+ similar requests in 30 days) is the natural growth path.

This document defines the spec. v4.3.0 ships **3 first entries**
in this format. v4.4.0+ can add more without touching code.

---

## Why this exists

The user designs features as **emotional flows**, not feature lists.
Each scenario they describe has the same shape:

1. A user-said phrase or context that triggers the butler's attention
2. An opening message the butler says first
3. A branch tree: what the butler does if the user responds A vs B vs nothing
4. A patience budget: how many times the butler tries before backing off
5. An important-thing override flag: does this scenario override the opt-out?

The reservoir spec captures all 5 as machine-readable fields so
the butler can **load, match, and run** a scenario without code
changes.

## The 5 fields (mandatory for every entry)

### 1. `trigger`

A list of phrases/keywords the butler watches for. Multi-match
strategies:
- `match: substring` (default) — case-insensitive substring match
- `match: regex` — full regex (for compound phrases)
- `match: llm_judge` — LLM decides (use sparingly, costs $)

Examples:
```yaml
trigger:
  match: regex
  patterns:
    - "(i'?m|am|getting) (proposing|engaged|married to)"
    - "propose to (my )?(girlfriend|boyfriend|partner)"
```

### 2. `opening`

The first message the butler sends when this scenario triggers.
**Must pass `passes_tone_check()` from proactive_flow.py.** Tone
guidelines in the `tone:` field are documentation, not enforced.

```yaml
opening: |
  Oh wow, congratulations! That's huge.
  If it'd help, I can put together a 3-week plan — venue, ring
  budget, reservation, the works. Want me to start that, or just
  celebrate for now?
tone: |
  Warm, gentle, never presumptuous. The user is nervous. Lead with
  congratulations, not a checklist.
```

### 3. `branches`

A YAML tree of `{user_input_pattern: response}`. Each leaf is
either:
- A direct `text:` reply
- A `start_skill: <skill_id>` (kicks off another skill)
- A `start_flow: <flow_id>` (starts a ProactiveFlow)
- A `close:` (marks the scenario as done)

```yaml
branches:
  - match: "(yes|yeah|sure|please|ok|do it)"
    action:
      start_flow: proposal_planner
  - match: "(no|not now|just celebrating)"
    action:
      text: "Totally fair. I'll be here if you need anything later. 🥂"
      close: true
  - match: "(later|tomorrow|next week)"
    action:
      text: "Got it. I'll check in with you [NEXT_CHECK_IN]."
      schedule: later
```

### 4. `patience`

How many follow-ups the butler sends before backing off. Decays
on opt-out (see `patience_decay`):

```yaml
patience:
  initial_messages: 3   # initial + 1 follow-up + 1 closing
  followup_after_s: 86400  # 24h after initial before first follow-up
  closing_after_s: 86400   # 24h after followup before "ok, I'll be quiet"
  decay:
    on_opt_out: 1          # each opt-out decrements initial_messages by 1
    floor: 0               # never go below 0
    reset_on_user_engagement: true
```

### 5. `important_thing`

Boolean. If `true`, the scenario overrides the user's chat opt-out
**only if** the user explicitly opted into it (e.g. a Goal they
created, a reminder they asked for). If `false`, the scenario
respects the opt-out entirely.

```yaml
important_thing: false   # the proposal-planner is conversational
                        # (the user's goals/reminders are important_thing: true)
```

## Optional fields

### `required_context`

A list of persona fields the butler MUST have before starting this
scenario. If any is missing, the butler asks for it before opening.

```yaml
required_context:
  - home_location        # we need to know where the user is
  - partner_name         # the proposal is for someone specific
```

### `next_scenario`

A scenario_id that naturally follows this one. Used to chain
scenarios (e.g. proposal-planner → wedding-outfit, in v4.5.0+).

```yaml
next_scenario: wedding_outfit
next_scenario_delay_days: 30  # wait 30 days before starting the next
```

### `tags`

For search/filtering in the future admin UI:

```yaml
tags: [lifecycle, romance, multi-day]
```

---

## Runtime contract

The butler has a single function:

```python
def try_match_scenario(
    user_message: str,
    user_id: uuid.UUID,
    active_scenarios: list[str],
) -> ScenarioMatch | None:
    """Returns the matching scenario_id and the opening text,
    or None if no scenario matches. Stops after first match
    (no scenario stacking)."""
```

The scheduler (60s tick) iterates over due scenarios and sends
the opening text via the v3.8.0 1-ping/week envelope (per the
v4.2.0 weekly envelope constraint).

The patience budget is tracked per (user_id, scenario_id) in a
new `scenario_patience` table (created in the v4.3.0 migration).
Opt-out signals come from the user clicking "pause" or from
`is_2turn_reask()` returning True (the conservative implicit
negative signal from v4.2.0).

The important-thing override is enforced at the scheduler level:
`scenario.important_thing == True` and `user_preferences.twin_tone_mode == 'congruent'`
overrides any user opt-out for that specific scenario.

---

## What's NOT in the spec (intentional)

- **No 3rd-party API calls in the spec itself.** The scenario
  references skills by ID; the skill does the API call. This
  keeps the spec language-only and human-readable.
- **No LLM prompts in the spec.** The skill's SKILL.md has those.
  The scenario is the *flow*, the skill is the *capability*.
- **No retention/storage config.** That's at the user-prefs level.
- **No analytics.** When v5.x needs them, add a separate
  `scenario_analytics` table — not part of the runtime spec.

## How to add a new entry

1. Copy the template below.
2. Fill in the 5 mandatory fields.
3. Add the file to `backend/app/scenarios/<scenario_id>.yaml`.
4. Commit. The butler picks it up at next startup. No code change.

## Template

```yaml
scenario_id: <unique_snake_case_id>
version: 0.1.0
description: <one-line summary>
trigger:
  match: substring  # or regex or llm_judge
  patterns:
    - "<phrase 1>"
    - "<phrase 2>"
opening: |
  <the opening message, multi-line OK>
tone: |
  <tone guidance, not enforced>
branches:
  - match: "<user reply pattern>"
    action:
      text: "<butler response>"
      # or: start_skill: <skill_id>
      # or: start_flow: <flow_id>
      # or: close: true
patience:
  initial_messages: 3
  followup_after_s: 86400
  closing_after_s: 86400
  decay:
    on_opt_out: 1
    floor: 0
    reset_on_user_engagement: true
important_thing: false
required_context: []   # optional
next_scenario: null    # optional
tags: []
```

---

## The 3 first entries (v4.3.0)

1. **`beach_photo`** — "I'm at the beach" / "we're at the beach" →
   butler asks for a photo to keep the conversation going.
2. **`out_with_friends`** — "I'm out with friends" / "hanging out
   with [name]" → butler texts later to check in, optionally asks
   about driving/Uber.
3. **`hiking_trails`** — "I went hiking years ago" / "I want to go
   hiking" → butler suggests trails near current location, asks
   where the user is if not known.

The proposal-planner and wedding-outfit (3-day reminder) flows
ship in v4.5.0+ when we have the full multi-day ProactiveFlow
runner (the v4.2.0 foundations are there, but the dedicated
scenario adapter is v4.5.0 work).

The auto-parts-finder, movie-recommendation, and what-happens-next
flows ship in v4.6.0+ when we have the per-skill 3rd-party API
contracts (eBay Motors, TMDB, IMSDB, etc.) signed off.
