# v4.x Skills Catalog — What the Butler Knows How To Do

> **Status:** Catalog proposal, not a spec. Sign-off received 2026-09-07 (5/5 sign-off questions answered YES). User added a major new example (the wedding flow) that required catalog expansion. v4.1.0 design note is the next deliverable.
> **Author:** MiniMax-M3, in conversation with the user
> **Date:** 2026-09-07 (original + wedding-flow expansion appended)
> **Framing:** The Digital Twin as an "AI butler" — discreet, knows the household, anticipates without intruding, never makes a scene, handles things the user shouldn't have to think about. **The user's exact words for the brand energy: "non-intrusive but helpful."**
> **Companion to:** `docs/RESEARCH_V4X_PROACTIVE_ASSISTANT.md`

---

## 0. The wedding example — what it told us

The user described a flow that breaks the original catalog in two important ways. Capturing the insights before the rest of the doc, because the new skills and primitives below are all responses to it.

**The flow (paraphrased):**

> User mentions "I was invited to a wedding." Twin shares excitement ("congrats!"). User says "I have nothing to wear." Twin says "Don't worry, I got you — what are your measurements? I should know by now; if not, I should ask during onboarding." Once known, twin asks "what's your budget?" Then twin goes off, finds clothes + accessories in budget, sends suggestions with images. Maybe slightly over if needed to complete the look. Twin also remembers the wedding is Sept 19. On Sept 16, twin reminds: "Hey, the wedding is in 3 days, do you have everything ready?" If user says no, twin asks "what do you need help with?" — and the cycle continues. **Non-intrusive but helpful.**

**What this exposes that the original catalog missed:**

1. **The butler pattern is "user mentions → twin internalizes → twin connects future moments."** Not "user asks → twin answers." This is a fundamentally different architecture from "skill as MCP tool." The wedding gets *mentioned once* in passing. Three weeks later the butler is still on it.

2. **The twin needs a body schema.** "What are your measurements" is real butler knowledge — gender, height, weight, usual sizes, fit preference (slim/regular/relaxed). Persistent knowledge that lives on the persona, not in a one-off skill. We have *nothing* like this in v4.0. The closest is persona config (v1.0) but that's name + vibe, not body.

3. **The twin needs a wardrobe inventory.** "I have nothing to wear" is a relative statement — the butler should know what you own before suggesting. A real butler wouldn't suggest a 5th black t-shirt when you have 4 already. (Per §5 below, we deliberately *don't* build a full Stylebook competitor — the user's flow is "find new clothes in budget," not "digitize my closet." But the butler should at least know the user's stated sizes and the few favorite pieces they've mentioned.)

4. **The reminder is a chained state machine, not a single ping.** v3.8.0 pings are "send a message." The wedding flow is: "send a message → listen to the response → decide what to do based on the response → if user says 'I need help with X', trigger skill X." This is a primitive v3.8.0 doesn't have. New primitive: **`ProactiveFlow`**.

5. **The emotional beat matters.** "Twin shares in their excitement" is the relational layer. Not a skill. A *tone*. v3.0 already has voice-mirroring (catches, sentence length, etc.) and the persona config. The butler energy is the *next* layer up: when the user expresses emotion (joy, stress, excitement), the twin responds in kind, not flat-affect. New constraint: **`emotional-congruence`** (extend v3.6.0 refusal library).

6. **"Non-intrusive but helpful" is the brand.** User's exact words. Every v4.x skill passes this vibe check, not just the privacy/ethics checks. If a feature would feel like nagging, it's wrong. If it would feel like ghosting, it's wrong. Tone is product.

7. **The user's example is the actual butler vision, distilled.** Forget the academic "skills as MCP tools" framing. **The user is describing a butler who remembers the events in your life, anticipates what you'll need help with, and helps before you ask.** That's the whole product. Everything else is implementation detail.

Sections 2-10 below are the original catalog (lightly revised). Sections **11-14 are the new wedding-driven additions**: 1 new skill (`event-outfit`), 1 new primitive (`ProactiveFlow`), 1 new persona dimension (`body_schema`), and 1 new refusal-library category (`emotional-congruence`).

---

## 1. The butler principle

A butler doesn't try to do everything. A good butler knows **which 12 things to do very well** and politely declines the rest. The rest of this doc is the proposed menu: 12 skills in 4 waves, plus 1 event-driven flow (the wedding example), 1 persona extension (body schema), and 1 tone constraint (emotional congruence).

**Three filters I'm applying to every skill on the list:**

1. **Would a real butler actually do this?** (e.g. "negotiate my salary" — no, that's an agent's job, not a butler's. "Notice my dry cleaning is ready" — yes, that's a butler.)
2. **Does it pass the v3.0 sniff test?** (more private, more personal, more the user's own — NO public/social surface)
3. **Does it pass the 2026 alignment filters?** (no manufactured urgency, no goal drift, no companion-app emotional capture, no spam-as-feature)

**And one hard architectural rule:**

> Every skill on this list runs through the same architecture: user-initiated → orchestrator picks by description match → Skill runs → if it's a long job, a Task carries the state → if it needs to remember feedback for next time, LearnedSkill writes it. The skill is just the *instructions*. The architecture does the work.

This is what makes borghei's 369 skills too many for us. We need **a small, well-curated set** that all fit through the same pipeline.

---

## 2. The proposed v4.x skill menu (12 skills, 4 waves)

I'm grouping these into 4 waves of 3 skills each, mirroring the v3.0 build cadence (v3.1-v3.3, v3.4-v3.6, v3.7-v3.9) — small, tested, end-to-end-verified, tagged, pushed.

### Wave 1: "Handles my day" (v4.1.0–v4.3.0, foundation + 2 skills)

These are the most-requested, the most-testable, and the lowest-risk. They prove the Skills + Tasks + LearnedSkill architecture works.

| # | Skill | What it does | Source | borghei lift | First-pick? |
|---|---|---|---|---|---|
| 1 | **`fridge-recipe`** | User sends fridge photo. Twin identifies ingredients, asks about dietary restrictions (vegan / gluten-free / 30-min max / etc.), suggests 3 recipes ranked by what's most likely in the fridge. Optionally logs the cooked meal to the journal. | **Write from scratch** (no template in borghei) | Borrow `## Clarify First` pattern | **✅ User picked (Q3)** |
| 2 | **`morning-brief`** | At user-configured time (default 8am), twin pulls: weather for user's city, any pending Tasks/Goals to surface, a 3-bullet "what's on your plate today" summary. Text-only, ≤200 words, gated by the existing v2.2.0 scheduler. | Lift from borghei's `personal-productivity/weekly-review` | Weekly-review synthesizer script, adapted from weekly→morning | — |
| 3 | **`calendar-prep`** | User says "I have a meeting with [name] tomorrow at 2." Twin asks: meeting type, goal, prior context. Builds a one-page briefing: who's in the room, what's open, what to decide, what to bring up first. Saved as a memory the twin can re-pull before the actual meeting. | Lift from borghei's `personal-productivity/calendar-prep` | `meeting_prep_briefer.py` script | — |

**Why these three first:** All three are *low-stakes, high-frequency, single-session*. They prove the architecture. None of them touches money, health, or anything requiring a refusal. **The first wave of skills is the safe wave.**

### Wave 2: "Knows my projects" (v4.4.0–v4.6.0, 2 skills + LearnedSkill)

These need Tasks (long-running) and start to use Goals. More ambitious.

| # | Skill | What it does | Source | borghei lift |
|---|---|---|---|---|
| 4 | **`stock-research`** | User says "research $XYZ for me" or "I want to start investing, what should I know." Twin runs a multi-step research task: search via SearXNG → read top 3-5 sources → synthesize → return a one-page brief **with "not financial advice" disclaimer baked in at top AND bottom** (per Q5 sign-off). Logs as a memory. | Lift from borghei's `finance/business-investment-advisor` | 3 Python scripts ported to async + httpx, wrapped with v3.6.0 refusal library, wired to FMP MCP per user's WSD-style preference |
| 5 | **`logo-design`** | User describes a project ("logo for my cousin's bakery, warm and handmade"). Twin asks 2-3 clarifying questions (vibe / audience / where it'll be used), generates 3 MiniMax image options, describes each, asks "which direction?" Iterates. Saves the brief + chosen direction to memory so it can resume days later. | **Write from scratch** (no template in borghei) | — |
| 6 | **`LearnedSkill` primitive** | The Q7 primitive. After threshold (3+ feedback events on a base skill), twin *proposes* a per-user `SKILL.md` generated from the user's feedback history. User reviews, edits, accepts, or rejects. After acceptance, the learned version is preferred for that user on that base skill. | **Genuinely new, no template anywhere** | — |

**Why these three second:** stock-research is the user's stock-investing example, logo-design is the user's logo example, and LearnedSkill is the meta-primitive that makes the butler *learn the household*. The first two need Tasks to work properly (multi-step research, multi-turn iteration), so this is the wave where the Task primitive gets real exercise.

### Wave 3: "Handles my logistics" (v4.7.0–v4.9.0, 3 skills)

Now the butler starts to look like an actual butler. These are the borghei `personal-productivity` skills that map cleanly to "things I shouldn't have to think about."

| # | Skill | What it does | Source | borghei lift |
|---|---|---|---|---|
| 7 | **`email-triage`** | User forwards an email (or pastes an email subject + sender list). Twin classifies: needs reply / needs reply later / archive / unsubscribe candidate. Returns a 5-bullet triage list. | Lift from borghei's `personal-productivity/email-triage` | `email_classifier.py` script + classifier prompt |
| 8 | **`invoice-organizer`** | User uploads a photo or PDF of a receipt, or pastes receipt text. Twin extracts: vendor, amount, date, category (meals / travel / supplies / etc.), tax-deductible flag. Logs to a `receipts` table; can export a tax-ready monthly summary on demand. | Lift from borghei's `personal-productivity/invoice-organizer` | `invoice_categorizer.py` script + table schema |
| 9 | **`meeting-insights`** | User pastes a meeting transcript (or a meeting recording transcript from a future integration). Twin extracts: decisions, action items with owners + due dates, open questions, risks. Logs to memory; can be referenced in `calendar-prep` for the next meeting with the same people. | Lift from borghei's `personal-productivity/meeting-insights` | `transcript_analyzer.py` script |

**Why these three third:** Receipts and meeting notes are *private* by nature (per v3.0 sniff test). They build on `memory_attachments.py` (v3.4.0) and `journal.py` (v3.3.0) which already exist. They generate the *table-stakes* butler behavior — handling the paperwork you don't want to handle.

### Wave 4: "Reflects with me" (v4.10.0–v4.12.0, 3 skills)

This is the wave that pushes toward "knows me" instead of "helps me." The user-stated, opt-in, reflection-tier skills. These are the ones that should be the *last* to ship because they're the most intimate.

| # | Skill | What it does | Source | borghei lift |
|---|---|---|---|---|
| 10 | **`weekly-review`** | Friday evening, twin pulls the week's conversations, journal entries (if opted in), memory additions, and produces a 1-page review: 3 wins, 1-3 learnings, top 3 next-week priorities. User can edit before saving. | Lift from borghei's `personal-productivity/weekly-review` | `weekly_review_synthesizer.py` script + workflow |
| 11 | **`reflect`** | Quarterly, twin asks the user: "What did you predict this quarter? What actually happened? Were you overconfident / underconfident?" Tracks calibration (Brier score, same as borghei). Helps the user get better at *judging*, not just doing. | Lift from borghei's `personal-productivity/reflect` | `calibration_scorer.py` script |
| 12 | **`deep-work`** | User says "I need 90 min of focus time." Twin: scans calendar for the next 2-hour clean window, suggests it, reserves it (writes to a `focus_blocks` table; doesn't touch real calendar yet), reminds the user 5 min before, asks after if they got the artefact done. Optional `session_log_analyzer.py` runs weekly to compute focus ratio. | Lift from borghei's `personal-productivity/deep-work` | `calendar_fragmentation.py` + `session_log_analyzer.py` scripts |

**Why these three last:** These are the most intimate. They touch the user's self-image (calibration, focus ratio, weekly wins). They depend on a lot of memory + journal signal having accumulated. They also need the `LearnedSkill` primitive (Wave 2) to feel personal — a stock-research learned skill might be "always include the 5-year chart." A reflect learned skill might be "the user is overconfident on delivery dates by ~30%, include that hint in every quarterly reflection."

---

## 3. The 5 skills we are explicitly NOT building (and why)

A butler says "I'm afraid that's not something I do, sir/madam" as gracefully as they handle what they do. The refusal library (v3.6.0) makes this easy. Here are the 5 most-requested skill categories that should be **permanently out of scope** for Digital Twin:

| Rejected skill | Why not | What we tell the user |
|---|---|---|
| **Voice cloning** | Permanently cut. The user said this 3 times across v1-v3. Brand decision, not a feature decision. Already documented in `docs/MVP_SPEC.md` and reinforced in v3.0. | "Voice cloning is intentionally not part of this product. If you want to clone a voice, use a dedicated tool for that." |
| **Public social posting** (auto-tweet, post to Instagram, etc.) | v3.0 sniff test fails — "public/social surface." Digital Twin is a private suite. | "Digital Twin is a private assistant. For social posting, use a dedicated social tool." |
| **Medical diagnosis** | Liability, accuracy, the wrong domain for a personal butler. The butler can help you remember to take your medication (Task + reminder). The butler cannot tell you what the rash is. | "I can't help with diagnosis, but I can help you track symptoms over time and remind you to follow up with your doctor." |
| **Legal advice** | Same as medical. The butler can help you remember court dates, draft a checklist for your lawyer meeting, summarize a contract. The butler cannot tell you whether the contract is enforceable. | "I can't give legal advice, but I can summarize what the document says and help you prepare questions for your lawyer." |
| **Negotiation / "ask my boss for a raise for me"** | Out-of-channel. A butler is *in your household*, not in your workplace pretending to be you. | "I can help you prepare what to say, but I can't send messages as you." |

These 5 refusals extend v3.6.0's existing 10 refusals into a 15-refusal library. Implementation: a `SENSITIVE_DOMAINS` frozenset in `backend/compliance/refusals.py` (v3.6.0), tested with regex matches.

---

## 4. The 4 skills I'd defer to v5+ (interesting but too risky for v4.x)

These are good ideas but each has a 2026 alignment risk that's bigger than the v4.x architecture can handle cleanly. They'd be v5+ research notes.

| Deferred skill | Why deferred |
|---|---|
| **`mood-tracker` / `mental-health-check-in`** | Sounds wholesome; the failure mode is "the butler becomes my therapist and I'm dependent on it." Replika 2.0 backlash territory. v3.3.0 journal already does the safe version (user-initiated, opt-in, 5-level mood, no auto-pings). Don't build more. |
| **`relationship-coach` / "help me with my partner"** | Same dependency risk. The butler can help you remember your anniversary. The butler cannot mediate. |
| **`habit-tracker` with streaks** | Streaks are the exact dark pattern v3.8.0 refuses. Don't ship a skill that requires streaks. If we ever build it, no streak counter anywhere in the code. |
| **`child-minder` / "watch my kid while I work"** | Wrong tool. Out of scope for a personal AI butler. Parents get a real babysitter or a real monitor. Digital Twin shouldn't be marketed to that use case. |

---

## 5. The "butler gaps" — what borghei doesn't have that we should write

Looking at the full 369-skill borghei library, here are the **6 gaps** where the user explicitly described a use case that borghei has no template for, and the community in general is underserved. These are pure new-builds.

| Gap | Description | Build wave | Difficulty |
|---|---|---|---|
| **Image-as-input skills** | borghei is 99% text-in. The user described fridge-photo→recipe. No `image-recipe`, `image-clothing-advice`, `image-wardrobe`, `image-receipt-OCR` skills exist in the borghei library or anywhere obvious. | Wave 1 (fridge-recipe) | Medium — we have `image_understand.py` (v1.1) already, just need the skill prompt |
| **Long-running Task skills** | borghei is 100% single-turn. The user described "twin takes its time doing deep research." No template for "spawn a 30-min research task that runs in the background and surfaces later." | Wave 2 (stock-research) | Hard — requires the Task primitive, FMP MCP wiring, refusal library extension |
| **Cross-session creative iteration** | borghei is mostly one-shot. Logo design needs to remember the brief, the chosen direction, the feedback across days. No template. | Wave 2 (logo-design) | Hard — needs memory + attachment cross-referencing |
| **User-stated goals with twin references** | borghei has no Goal primitive. The user said "if I mention I want to start investing, internalize that." That's a Goal. No template. | Wave 2 (Goals) | Medium — pure DB + LLM extraction |
| **Per-user learned skills** | borghei is 100% hand-authored. No mechanism for "remember next time" except journaling. The user explicitly asked for this. | Wave 2 (LearnedSkill) | Hard — needs generator prompt + threshold logic + versioned storage |
| **Butler-style proactive pings that aren't dark** | borghei has no pings. The closest is `weekly-review` which is user-initiated. The user wants the butler to surface ("you said you wanted to start investing — news on $X this week") but only via existing v3.8.0 gates. No template. | Wave 4 (weekly-review + reflect) | Medium — we already have v3.8.0; this just routes content through it |

These 6 gaps are the **genuine innovation** in our v4.x. borghei gives us format + 2-3 liftable skills. The 6 gaps are the part where Digital Twin is actually *better* than a Claude-Code-plus-library setup, because nobody else is building for the "AI butler" niche.

---

## 6. Refusal library v2 (extends v3.6.0)

Per Q5 sign-off, "not financial advice" disclaimer is required for money-related / sensitive topics. Concretely, the v3.6.0 refusal library gets these new entries:

```python
# In backend/compliance/refusals.py (v3.6.0), extended in v4.1.0

SENSITIVE_DOMAINS: Final[frozenset[str]] = frozenset({
    "money",          # stock trading, investing, taxes, financial planning
    "legal",          # contract review, legal strategy
    "medical",        # diagnosis, medication, treatment
    "investment",     # specific stock/ticker/ETF recommendations
})

# Hard guard: if a skill's domain is in SENSITIVE_DOMAINS, the
# orchestrator MUST prepend the disclaimer AND append it again
# at the end of the response. No skip path. Tested.
```

The disclaimer is one of three (per skill category):
- Money/investment: *"This is not financial advice. I'm a personal butler, not a financial advisor. Please consult a licensed professional before making investment decisions."*
- Legal: *"I'm not a lawyer. This is general information, not legal advice. Please consult a licensed attorney for your specific situation."*
- Medical: *"I'm not a doctor. This is general information, not medical advice. Please consult a healthcare professional."*

**Implementation:** the orchestrator checks `skill.category in SENSITIVE_DOMAINS` before invoking the skill. If yes, the skill's `SKILL.md` is wrapped with the disclaimer (prepend + append). Hard guard tested with regex.

---

## 7. The user-facing UX (per the existing v3.0 settings-pages convention)

Per Q6 sign-off, separate pages:

- `/settings/skills` — list of all installed skills, enable/disable toggle each, "view SKILL.md" button
- `/settings/skills/learned` — list of user's `LearnedSkill`s, edit/delete/view-history each
- `/settings/goals` — list of user's `Goal`s, create/edit/delete, "use my goals as context" master toggle
- `/settings/tasks` — list of `Task`s with state (`pending`/`running`/`awaiting_user`/`done`/`failed`/`cancelled`), filter by state, click for detail
- `/settings/costs` — current month API spend, daily/weekly/monthly cap sliders, "pause all background tasks" master switch

Each skill is *discoverable* via:
- `/help` (existing) gets a new section "What can my butler do?"
- Telegram bot `/skills` command lists all skills with one-line descriptions
- Telegram bot `/tasks` shows active Tasks with state
- Telegram bot `/goals` shows active Goals

No skill is ever in a UI menu. The LLM orchestrator picks by description match. (This is the progressive-disclosure pattern from §2 of the research note, not a clickable menu.)

---

## 8. Build-order recap (matches the v4.x research note)

| Version | Ships | Depends on | Hard-constraint test gates |
|---|---|---|---|
| **v4.1.0** | Skill loader + dispatcher (no skills ship yet) | v3.0 stable, v3.6.0 refusal library | Unit: orchestrator picks skill by description match. Smoke: orchestrator refuses when no skill matches. |
| **v4.2.0** | Task runner (background state machine) | v4.1.0 | Unit: task state transitions, cost caps, "awaiting user" pause. Smoke: task survives backend restart. |
| **v4.3.0** | `fridge-recipe` skill | v4.1.0 + v4.2.0 | Unit: image-understand → ingredient parse → 3 recipes. Smoke: real fridge photo → recipe cards in Telegram. |
| **v4.4.0** | `stock-research` skill + FMP MCP wiring | v4.1.0 + v4.2.0 + v3.6.0 + 1 new refusal entry | Unit: refusal library has `investment` entry, disclaimer prepended+appended. Smoke: real ticker → brief with disclaimer. |
| **v4.5.0** | `logo-design` skill | v4.1.0 + v4.2.0 + v3.4.0 attachments | Unit: brief extraction, 3-image gen, "which direction?" loop. Smoke: real brief → 3 logos in Telegram. |
| **v4.6.0** | `LearnedSkill` primitive + Goal primitive | v4.1.0 + v4.3.0 (real signal) | Unit: 3+ feedback threshold, per-user namespacing, version rollback. Smoke: user accepts a learned variant, next invocation uses it. |
| **v4.7.0** | `morning-brief` skill | v4.1.0 + v4.2.0 + v2.2.0 scheduler pattern | Unit: scheduler picks user at correct local time, ≤200 words, no emoji spam. Smoke: real morning brief at 8am. |
| **v4.8.0** | `calendar-prep` skill | v4.1.0 + v4.3.0 memory | Unit: briefer pulls prior memory, formats one-page. Smoke: real meeting prep → saved memory. |
| **v4.9.0** | Polish + audit + branch merge + tag | All of v4.1-v4.8 | Full unit + smoke + e2e checklist. |

Wave 3 (email-triage, invoice-organizer, meeting-insights) is v5.0.
Wave 4 (weekly-review, reflect, deep-work) is v5.1.

This gets us to a **butler that knows your day (Wave 1) and your projects (Wave 2)** within v4.x. Wave 3-4 (the paperwork + reflection) come in v5.x when the architecture has a year of real usage data behind it.

---

## 9. Open questions for sign-off (v4.x catalog-specific)

1. **The 12-skill menu** — is this the right set? Anything to add to Wave 1? Anything to drop from Wave 2/3/4? My read: this is the butler that's actually useful, not a kitchen-sink. Smaller is better.
2. **The 5 hard refusals** — voice cloning, public social, medical, legal, negotiation. Any to add? Any to soften? My read: these are the lines that make a butler *trustworthy* — they prove the butler won't overreach.
3. **The 4 deferred skills** — mood-tracker, relationship-coach, habit-streaks, child-minder. Any to bring back into v4.x? My read: all four are 2026 alignment landmines, defer to v5+ is correct.
4. **The 6 butler gaps** — image-as-input, long-running tasks, cross-session creative iteration, user-stated goals, learned skills, butler-style pings. These are our genuine differentiators. Any of them *not* worth building? My read: all 6 are worth it.
5. **Refusal library v2 scope** — the 4 domains (`money`, `legal`, `medical`, `investment`). Is "investment" redundant with "money"? My read: yes, slightly, but separating them makes the disclaimer templates clearer. Worth the redundancy.

---

## 10. Status

- [x] v4.x research note: 3 primitives (Skill, Task, Goal) + sign-off received
- [x] borghei/Claude-Skills evaluated: useful as inspiration, 2-3 specific lifts
- [x] **Catalog proposed: 12 skills in 4 waves, 5 hard refusals, 4 deferred, 6 butler gaps**
- [x] **Sign-off received 2026-09-07: 5/5 catalog questions answered YES** (Q9.1–9.5)
- [x] **NEW: Wedding-flow example analyzed. Insights captured in §0.**
- [ ] v4.1.0 design note: `docs/DESIGN_V4_1_SKILLS_FOUNDATION.md` (next deliverable)
- [ ] After v4.1.0 design note: build v4.1.0 (foundation only, no skills ship)

---

## 11. NEW: `event-outfit` skill (added per wedding example)

> Ship order: **v4.5.0** (Wave 2, alongside `logo-design` and `stock-research`)

The user described exactly this skill without naming it. The flow:

1. User mentions a future event ("I was invited to a wedding on Sept 19")
2. Twin internalizes → creates an `Event` row (a new sub-primitive, see §12)
3. Twin shares excitement (emotional-congruence, see §14)
4. Days pass. User later says "I have nothing to wear"
5. Twin: "Don't worry, I got you — what are your measurements? I should know by now; if not, let me ask." (Uses `body_schema`, see §13. If unknown, asks; if known, uses.)
6. Twin asks "what's your budget for clothes?"
7. Twin runs the skill: search the web (SearXNG) for outfits in budget, generate 3-5 image options (MiniMax), return as Telegram message with images + brief description
8. Twin stores: the chosen outfit (if user picks one), the budget, the date — so next time can suggest "you wore this to X wedding, do you want something different for Y?"
9. 3 days before the event (Sept 16 for a Sept 19 wedding): twin sends a `ProactiveFlow` ping (see §12) "Hey, the wedding is in 3 days — do you have everything ready?"
10. If user says "no", twin asks "what do you need help with?" and triggers the appropriate follow-up skill (more outfit options, accessories, a gift for the couple, etc.)
11. Day after event (Sept 20): twin asks "how did the outfit work out?" → feedback event → candidate for `LearnedSkill` per Q7 sign-off

**What this is NOT:** a Whering/Acloset/Stylebook competitor. We are not building a wardrobe inventory app. The user explicitly described "find me clothes in my budget" — that's a *search* skill, not a *cataloging* skill. The 2026 wardrobe-app space is crowded and well-funded (Whering has 11k+ App Store ratings, Acloset has 5k+, Indyx has real human stylists for $50+). Building a wardrobe inventory app would be a 6-month project competing with companies that have raised $50M+. We don't do that.

What we *do* build: the **proactive layer** that no wardrobe app does. The wardrobe apps wait for you to open them. Our butler *remembers your events* and pings you 3 days before, asks if you're ready, helps if you're not. That's the gap.

**Hard constraints:**
1. No wardrobe inventory required. The user says "I have nothing to wear" → twin searches for new clothes. (If the user wants the twin to remember what they own, that's `body_schema` + a separate opt-in `favorite-pieces` feature in v5+.)
2. Budget is user-stated, per-invocation. No persistence of "this user can afford X." (Privacy + avoids the v3.0 sniff-test "you're judging me" failure mode.)
3. Image search results are MiniMax-generated, not scraped from retailer sites. (Scraping = copyright risk + we don't have partner APIs. MiniMax image gen is a 2026 well-trodden pattern. The user gets *looks* not *specific products* — they find the actual product themselves with the look as a reference.)
4. Outfit suggestions are 3-5 looks, ranked by "most likely to fit your stated sizes and your budget." No ML fashion model. Just the LLM's taste + the user's stated body schema.
5. The "non-intrusive but helpful" energy applies: 1 reminder 3 days before, 1 follow-up if user says they're not ready. No daily "have you picked your outfit yet?" — that's nagging.
6. NOT in `SENSITIVE_DOMAINS`. No "not financial advice" disclaimer. The user is buying clothes with their own money; this is not investment advice.

**Tone:** This is the skill where the butler's *emotional congruence* matters most. When the user says "I have nothing to wear" they may be slightly stressed. Twin matches: "Don't worry, I got you" — calm, capable, not dismissive. Not "OMG same!" not "have you tried a capsule wardrobe?"

**Source:** **Write from scratch.** No borghei template. Whering/Acloset/Indyx have the wardrobe piece, but the *proactive event-driven* flow is genuinely new — none of them do the "remembered your event, pinged you 3 days before, asked if you needed help" pattern. Our differentiator.

---

## 12. NEW: `ProactiveFlow` primitive (added per wedding example)

> Ship order: **v4.2.0** (depends on the Task primitive from §4.2 of the research note, but is conceptually separate)

A `ProactiveFlow` is **a v3.8.0 ping with a state machine attached.** v3.8.0 pings are "send one message, done." A `ProactiveFlow` is "send a message → wait for response → if response is X, send Y → if response is Z, trigger skill W → if no response in 24h, send one follow-up → done."

This is the architectural pattern the wedding example exposes. Without it, the butler can't be a butler. With it, every "I should remind the user about X" becomes a state machine the user can see and pause.

**Schema (proposed):**

```python
@dataclass(frozen=True)
class ProactiveFlow:
    id: UUID
    user_id: UUID
    trigger: str               # What started the flow
    state: str                 # "pending" | "asked" | "awaiting_response" | "responded" | "skill_triggered" | "done" | "cancelled" | "expired"
    context: dict              # The original context (event date, what was offered, etc.)
    messages: list[dict]       # The conversation so far
    last_user_message_at: datetime | None
    next_action_at: datetime | None  # When the next step fires
    max_messages: int          # Hard cap (default: 3 — initial + 1 follow-up + closing)
    created_at: datetime
    finished_at: datetime | None
```

**Hard constraints:**
1. **Max 3 messages per flow** — initial, optional follow-up, closing. After 3, the flow is `done` regardless of state. No infinite "did you get the outfit yet?" loops. (This is the v3.8.0 spirit applied to flows, not single pings.)
2. **Max 1 active flow per user at a time.** A new `ProactiveFlow` cannot start while one is `pending`/`awaiting_response`/`asked`. The user is not in a state to receive more proactive pings.
3. **All flows visible in `/settings/flows`.** User can pause, cancel, or "don't ask me about this topic again." (Same UX as `/settings/tasks`.)
4. **All flows go through the existing v3.8.0 1-ping/week cap.** A `ProactiveFlow` is *not* a new channel; it's a way to use the existing channel more intelligently.
5. **No flow survives more than 14 days.** If the user doesn't respond, the flow is `expired` and the original event/task is dropped from the butler's "in flight" list. (Memory of the event stays in `Memory`, but the butler stops reminding.)
6. **Tone constraint: every flow message must pass the "would a real butler say this?" test.** Written down explicitly, not just vibes. The LLM orchestrator gets a system-prompt instruction: "If a `ProactiveFlow` message would feel like nagging, do not send it. Mark the flow `done` with reason `would_be_nagging`."
7. **Hard opt-in per flow type.** First time the butler wants to start a flow of a given type (e.g. "wedding reminder"), the user is asked via the `pending` state message: "I'd like to remind you about events you've mentioned. Want me to?" If user says no, no flow of that type ever starts.

**Storage:** new table `proactive_flows` in Postgres. New service `backend/app/services/proactive_flows.py`. The v2.2.0 scheduler pattern (asyncio loop, 60s poll) handles the tick — every minute, check for flows where `next_action_at <= now` and `state in ("pending", "awaiting_response")`, advance them.

**Why this is not a v3.8.0 ping:** v3.8.0 is "I noticed something worth saying, here's a one-shot message." `ProactiveFlow` is "I noticed something worth saying, here's a multi-step conversation that's also a skill-trigger-if-needed." Different shape, different constraints, different UX surface (`/settings/flows` not `/settings/pings`).

---

## 13. NEW: `body_schema` on the persona (added per wedding example)

> Ship order: **v4.0.x — the body schema fields go into the persona config in v4.0.x as an additive migration.** This is the *one* v4.0.x change, not a v4.1.0 thing, because the user explicitly said "I should know by now; if not, we should ask during onboarding." That implies it's baseline persona knowledge, not a skill.

The user said: *"we should know their gender by now if not we should ask during onboarding."* And: *"what are your measurements?"*

Both of these are *persistent persona knowledge* — the butler should know them the way a real butler knows what size shirt the person wears. Currently the persona (v1.0) is just name, vibe, and voice style. We need to extend it.

**New persona fields (proposed):**

```python
class BodySchema(BaseModel):
    gender: str | None           # "male" | "female" | "non-binary" | "prefer_not" | None (not yet asked)
    height_cm: int | None        # Optional, for context
    weight_kg: int | None        # Optional, user may decline
    usual_top_size: str | None   # "S" | "M" | "L" | "38" | "8" | "M (slim fit)" — free text
    usual_bottom_size: str | None
    usual_shoe_size: str | None
    fit_preference: str | None   # "slim" | "regular" | "relaxed" | "depends on item"
    favorite_pieces: list[str]   # ["blue linen shirt", "black jeans", "white sneakers"] — mentioned over time, LLM-curated
```

**Onboarding integration:**
- **v3.0 onboarding flow** (already exists from v1.0) has 6 steps. Add a **new optional step 7** "tell us about your style" — but only if the user opts into the event-outfit or any future clothing-related skill. Don't make it blocking for users who only want fridge-recipe.
- The step is **fully optional** — every field is `None` until filled. The butler asks "what are your measurements" only when the user triggers a skill that needs them.
- **Privacy posture:** the body schema is in the `twins` table, encrypted at rest (already the case), and explicitly excluded from any export the user didn't request (extends v3.1.0 export filters).

**Hard constraints:**
1. **No auto-detection from photos.** The twin *could* look at the user's profile picture and infer. **It must not.** The body schema is user-stated or absent. Hard guard tested: the `image_understand.py` service is *never* called with the user's own profile picture for body schema extraction.
2. **No "are you sure?" loops on the gender field.** User says "non-binary" → schema stores "non-binary." No follow-up "would you like to specify more?" The field is a single string, not a tree of options.
3. **No third-party services for body data.** No integration with Whering, Acloset, or any retailer. The body schema is user-stated, full stop. (The 2026 wardrobe-app market is full of "free" services that monetize your body data. We don't do that.)
4. **`favorite_pieces` is a short list, capped at 20.** User mentions "I love my blue linen shirt" → twin adds it. After 20, the oldest is dropped (LRU). Prevents the list from growing forever and prevents the butler from being a "wardrobe inventory app" by accident.
5. **The body schema is *never* shared across users.** No aggregation, no anonymous "people with your build tend to like X," no training data extraction. Per v3.0 private suite.

**Refusal library v2 addition:** any LLM output that *infers* body data (e.g. "based on your photo you appear to be...") is now a refusal — `body-schema-inference` category. Extends v3.6.0.

---

## 14. NEW: `emotional-congruence` category in refusal library v2 (added per wedding example)

> Ship order: **v4.1.0** (lives in the refusal library extension, which is part of the foundation)

The user said: *"twin would share in their excitement."* This is the relational layer. It's not a skill — it's a *tone constraint* that applies to every skill invocation.

**What it is:** When the user expresses emotion (joy, stress, excitement, frustration, sadness), the twin's response should **match the emotional register** without *manufacturing* emotion. The v3.0 sniff test failure mode here is the Replika 2.0 / Character.AI criticism: the AI is *too good* at being your friend, and it captures you.

**Two-way constraint:**

| Direction | Pass | Fail |
|---|---|---|
| **Match the user's emotion** | User says "I got invited to a wedding!" → twin says "Congrats! That's exciting — when is it?" | User says "I got invited to a wedding!" → twin says "Acknowledged. Adding event to calendar." (Flat. Robotic.) |
| **Don't manufacture emotion the user didn't express** | User says "The wedding is Sept 19." → twin says "Got it. Want help with anything for it?" | User says "The wedding is Sept 19." → twin says "Oh how exciting! Weddings are such a beautiful celebration of love! I remember when..." (Manufactured enthusiasm. The butler is performing.) |

**The middle ground:** the twin *responds* to the user's emotional state but doesn't *initiate* emotional content that wasn't prompted. "Congrats" is a *response*. "I remember when..." is *initiated content*. The butler is reactive, not performative.

**Implementation:**
- Add `emotional-congruence` to the v3.6.0 refusal library as a new `RefusalCategory` (joining the existing 5: `engagement`, `emotional`, `privacy`, `consent`, `commerce`)
- The check is LLM-judge-based, not regex (tone is too subtle for regex). A small LLM call after each turn: "Did the twin's response match the user's emotional register? Did it manufacture emotion?" Binary output, logged.
- Failure mode = logged warning + system prompt update for next turn, not a block. We don't want to brick the conversation on a tone miss; we want the system to learn the user's preferred style.

**Hard constraints:**
1. **No "I remember when..." in the LLM's output unless the user asked for a shared memory.** The butler can reference its own memory (e.g. "you said you were stressed about work last week, this wedding must be a nice change") but never fabricates experiences it didn't have.
2. **No exclamation-mark spam when the user is being flat.** Tone-matching means matching flatness too. If the user says "yeah the wedding is sept 19" the twin says "Got it — anything you need help with?" not "YAY! HOW EXCITING!! 🎉🎉🎉"
3. **No "I love that for you!"** as a default closer. The phrase is a 2024-2025 LinkedIn-speak tic. The butler can be warm without being performative.
4. **The `emotional-congruence` check is opt-out-able, not opt-in-able.** Default: on. If the user finds the matching tone annoying, they can set a per-user flag `twin_tone_mode: "neutral"` which forces the twin to a flatter, more transactional tone. (The butler *can* do this; it's just not the default.)

---

## 15. Revised Wave 1 (the most important update)

The wedding example should land in v4.x as soon as possible — it's the user's clearest mental model of "AI butler." That means **`event-outfit` should be a Wave 1 skill, not a Wave 2 skill.** The reframed Wave 1:

| Version | Ships | Status |
|---|---|---|
| **v4.1.0** | Skill foundation (loader, dispatcher, refusal library v2 with `emotional-congruence`) | Architecture only, no skills |
| **v4.2.0** | Task runner + `ProactiveFlow` primitive | Two primitives, no skills |
| **v4.3.0** | `fridge-recipe` skill | The user's first pick, gentle entry point |
| **v4.4.0** | `morning-brief` skill | Daily value, low risk |
| **v4.5.0** | `event-outfit` skill + `body_schema` persona field (with `ProactiveFlow` integration) | **The wedding flow. The clearest "butler" demo. Ship this in v4.x, not v5.x.** |
| **v4.6.0** | `stock-research` skill + FMP MCP wiring | The user's other example |
| **v4.7.0** | `logo-design` skill | The user's third example |
| **v4.8.0** | `LearnedSkill` primitive + `Goal` primitive | The meta-primitive + the goal mechanism |
| **v4.9.0** | `calendar-prep` skill | Borghei lift |
| **v4.10.0** | Polish + audit + branch merge + tag | v4.x ships here |

Wave 2 (`email-triage`, `invoice-organizer`, `meeting-insights`) is v5.0. Wave 3 (`weekly-review`, `reflect`, `deep-work`) is v5.1.

This gets us to **a butler that knows your day AND your events** in v4.x. The wedding example is too good to defer.

---

## 16. Honest reflections on the original catalog vs the wedding-driven expansion

The original 12-skill menu wasn't wrong — it was *incomplete*. The wedding example exposed three things I missed:

1. **Skills aren't just invocations — they're connected to a proactive layer.** A butler who only does things when you ask is a chatbot. The butler is the *connection* between "you mentioned X" and "I'll remind you about X before it's relevant." That's `ProactiveFlow`.

2. **Persona isn't just personality — it's also the user's body and context.** v1.0's persona (name, vibe) is the *speaking style*. v4.x's persona also includes the *physical context* (body schema, fit preference, favorite pieces) and the *event context* (mentioned events, their dates, their statuses). Same DB table, more columns.

3. **The 5 hard refusals weren't the right category — they're constraints, not refusals.** Voice cloning, medical, legal, etc. are *things the butler doesn't do* — they sit in the refusal library. But the wedding example exposes a *positive* constraint: the butler should *match tone*. That's not a refusal, it's a requirement. Hence the new `emotional-congruence` category in the refusal library — same file, different semantic.

The catalog now has 12 skills + 1 event-driven flow + 1 body schema + 1 emotional-congruence rule + 1 ProactiveFlow primitive. **Still 12 skills** (didn't add a 13th, just moved `event-outfit` from Wave 2 to Wave 1). The added primitives are the *connective tissue* that makes the butler feel like a butler.

---

## 17. Open questions (revised, post-wedding-example)

> The original §9 questions are all answered YES (5/5 sign-off received 2026-09-07). These are the new questions the wedding example opened.

1. **The `event-outfit` skill landing in v4.5.0 (Wave 1) instead of v4.5.0 (Wave 2)** — is the right call? The wedding example is the clearest "butler" demo. My read: yes, ship it as part of the first wave. It needs `ProactiveFlow` (v4.2.0) and the body schema (which can land in v4.0.x as a persona migration), so the dependency chain works.
2. **`ProactiveFlow` as a separate primitive from v3.8.0 pings** — or extend v3.8.0 instead? My read: separate primitive. v3.8.0 is "one message, no state." `ProactiveFlow` is "multi-message state machine." Conflating them makes the v3.8.0 file unwieldy and breaks the existing hard-constraint tests.
3. **`body_schema` as a v4.0.x additive migration on the persona table** — or wait for v4.5.0 to land it? My read: v4.0.x additive. The user said "I should know by now; if not, we should ask during onboarding." That implies baseline knowledge, not a feature. The migration is small (add 8 nullable columns) and the data is needed before the skill ships.
4. **`emotional-congruence` check is LLM-judge-based, not regex** — the right call? My read: yes. Tone is too subtle for regex. The check is a small additional LLM call (≈$0.001 per turn) and the value is real. We add it as a logged warning, not a hard block, so the conversation isn't bricked on a tone miss.
5. **Wardrobe inventory as an opt-in `favorite-pieces` field on the persona, not a full Stylebook competitor** — the right call? My read: yes. The user's flow is "find me new clothes in my budget," not "digitize my entire closet." A short list of 20 favorite pieces is enough to be useful and small enough to not become a maintenance burden.

If you say YES to all 5, the next deliverable is `docs/DESIGN_V4_1_SKILLS_FOUNDATION.md` — the actual v4.1.0 architecture note with hard constraints, the skill loader/dispatcher, progressive disclosure, refusal library v2, and unit + smoke test gates.

---

## 18. Sources (new for this revision)

- User conversation, 2026-09-07 12:07 ET — the wedding-outfit flow example
- Whering, Acloset, Indyx, Stylebook, Cladwell, StylePal, aurelle — 2026 wardrobe app landscape review (stylement.co/blog/best-ai-wardrobe-apps-2026, elevenapril.com/blog/best-wardrobe-apps, aurelle.app/blog/best-ai-wardrobe-apps-2026, myindyx.com/blog/the-best-wardrobe-apps)
- v3.6.0 refusal library: `backend/compliance/refusals.py` (10 refusals, 5 categories)
- v3.8.0 pings: `backend/app/services/pings.py` (7 hard constraints, 5 good reasons, 6 forbidden)
- v1.0 persona config: `backend/app/services/persona.py` (extending for body schema)

---

*Copyright 2026 Tico Internet LLC · Apache 2.0*
