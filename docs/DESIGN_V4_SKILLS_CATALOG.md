# v4.x Skills Catalog — What the Butler Knows How To Do

> **Status:** Catalog proposal, not a spec. Sign-off required before any v4.x code.
> **Author:** MiniMax-M3, in conversation with the user
> **Date:** 2026-09-07
> **Framing:** The Digital Twin as an "AI butler" — discreet, knows the household, anticipates without intruding, never makes a scene, handles things the user shouldn't have to think about.
> **Companion to:** `docs/RESEARCH_V4X_PROACTIVE_ASSISTANT.md`

---

## 1. The butler principle

A butler doesn't try to do everything. A good butler knows **which 12-15 things to do very well** and politely declines the rest. The rest of this doc is the proposed menu.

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
- [ ] **AWAITING SIGN-OFF on the catalog** before writing v4.1.0 design note
- [ ] After sign-off: write `docs/DESIGN_V4_1_SKILLS_FOUNDATION.md` (the architecture, hard constraints, test gates)
- [ ] After v4.1.0 design note: build v4.1.0 (foundation only, no skills ship)

---

*Copyright 2026 Tico Internet LLC · Apache 2.0*
