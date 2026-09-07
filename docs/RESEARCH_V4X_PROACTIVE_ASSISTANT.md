# Digital Twin v4.x+ Research: From Persistent Profile → Proactive Personal Assistant

> **Status:** Research, not a spec. No code yet. Sign-off received (§4.6), awaiting v4.1.0 design note.
> **Author:** MiniMax-M3, in conversation with the user
> **Date:** 2026-09-07 (borghei evaluation + sign-off answers appended)
> **Audience:** User (Gerald / Tico Internet LLC) for direction sign-off

---

## 1. The question

Digital Twin v4.0.0 ships a *persistent digital profile*: the twin knows you, remembers you, talks to you. The user is now asking: **how do we evolve from "twin that knows me" → "twin that helps me with my life"?**

Three concrete examples the user gave:

1. **Stock investing research** — "I want to learn about $XYZ, give me a deep dive" → twin does the research, comes back later with findings
2. **Logo design help** — "I'm working on a logo for my cousin's bakery" → twin uses MiniMax image gen to draft ideas, iterates
3. **Fridge-photo recipe** — *send a photo of your fridge* → twin looks at it, suggests recipes

Two soft constraints the user named:

- **Spontaneous, not scripted** — the LLM decides if/when to surface research, not a cron
- **Doesn't have to happen right away** — "the twin takes its time doing deep research"

This document surveys the 2026 industry landscape, audits what Digital Twin already has, and proposes a v4.x+ direction. **Nothing is built yet — this is a research note for sign-off.**

---

## 2. What the 2026 industry does (survey)

### 2.1 The "assistant" landscape has split into four archetypes

| Archetype | Examples | Proactive? | User-owned? | Background work? |
|---|---|---|---|---|
| **Conversational assistant** (proactive features bolted on) | ChatGPT Plus, Claude Pro, Gemini Pro | Sort of | No (vendor cloud) | Yes (scheduled tasks) |
| **Self-hosted second-brain** (knowledge graph + retrieval) | Mem0, Supermemory, Second Brain, Vellum | Some | Yes | Limited |
| **Companion app** (relational AI, not task-doing) | Replika, Nomi, Kindroid | Mostly no (passive companion) | Partial | No |
| **Agentic coding/research tool** (autonomous loops) | Claude Code, Manus, Devin | N/A (always active when you ask) | No | Yes (per session) |

**Key insight:** the user's "twin that helps with my life" sits *between* archetypes 1 and 2, with relational continuity from archetype 3. None of the four do all three well. **This is the actual market gap.**

### 2.2 Three core 2026 patterns that map to the user's examples

#### A. Skills (Anthropic Agent Skills, "folders of reusable instructions")

- A **Skill** = a folder with a `SKILL.md` containing instructions + optional scripts/resources/assets
- Three-level progressive disclosure: YAML frontmatter (always loaded) → SKILL.md body (loaded on relevance) → linked files (on-demand)
- Skills are *invoked* by LLM judgment, not by the user picking from a menu
- Cross-surface: same Skill works in Claude.ai, Claude Code, API
- **Maps to user's examples:** "logo design help" → twin invokes a `logo-design` skill that knows how to use MiniMax image gen with iteration; "stock research" → twin invokes a `stock-research` skill that has a SearXNG → reading → summarization → disclaimer workflow baked in

Reference: <https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview>, <https://github.com/anthropics/skills>

#### B. Background tasks / scheduled agents (ChatGPT Tasks, June 17 2026)

- Two flavors:
  1. **Scheduled tasks** — one-time or recurring ("every Monday at 8am, draft a weekly review")
  2. **Monitoring tasks** — proactive surveillance ("tell me when X changes or is worth reporting")
- Hard constraints OpenAI set:
  - One run per hour per task (frequency cap)
  - Unattended tasks may auto-pause after inactivity
  - Free tier: max 1 task/day
  - Active-task caps: Free 3 / Plus 5 / Pro 15
- **Maps to user's "twin takes its time doing deep research":** twin can pick up a "research this stock for me" message, kick off a long-running task, and surface the result when the user comes back. The task is *triggered by a user message*, not by a cron.

Reference: <https://help.openai.com/en/articles/10291617-tasks-in-chatgpt>

#### C. Proactive second-brain pings (KAIROS, Mem0 "user_profile" pattern)

- KAIROS (academic) — persistent background agent with **tick-based heartbeats**: when no user message is pending, the system injects a `<tick>` prompt and the model decides whether to act or sleep. SleepTool = economic throttling (each wake-up costs an API call; prompt cache expires after 5min idle).
- Chen et al. 2025 finding: **proactive AI assistants increase task completion by 12–18% but reduce user preference at high frequencies.** I.e. there's an optimum. We already enforce this with v3.8.0's `MAX_PINGS_PER_WEEK=1`.
- Mem0's "user_profile" + Zep's "user graph" pattern: structured facts the model sees *every turn*, plus a separate retrievable-memory layer. **We already have both** in v1.2.0 (persona + semantic memory).

### 2.3 The "memory + skills + background tasks" recipe

A 2026 production personal assistant is basically:
1. A persistent memory layer (we have this: v1.2.0 + v3.3.0 journal + v3.4.0 attachments)
2. A skill library (we don't have this; v3.5.0 MCP tools are similar but not user-facing)
3. A scheduler that respects the user (we have v2.2.0 for video; v3.8.0 pings cover *initiation*, not *task execution*)
4. A "good reason" gate so it doesn't get annoying (we have v3.8.0)
5. A model that decides *when* to act (we have v3.8.0's pings; we don't have for skill *execution*)

**Gap analysis:** the missing piece is the *skill library + autonomous task runner* that sits between "user asked once" and "twin finished a 30-min research project and shows you the result."

---

## 3. What Digital Twin already has (audit against the examples)

I went through `backend/app/services/`. Here's what maps to the user's three examples **today** (no code change needed):

| User example | What already exists | What it would do today | Gap |
|---|---|---|---|
| **Stock research** | `SearXNGClient` (v1.0) + `OllamaClient` + MiniMax LLM (via image-01 only) | If you ask in chat, twin can: search the web, read a page, summarize. **One-shot, not backgrounded.** | No multi-hour research, no persistent research result, no "I'll get back to you on this" |
| **Logo design** | `MiniMaxImageGen` (v1.1) + `MiniMaxImageUnderstand` (v1.1, MiniMax-VL-01 VLM) | Twin can: ask clarifying questions, generate an image, **describe the user's feedback photo**, regenerate. **One-shot conversation loop, not iterative.** | No "save the design session" → no persistence across days. No "iteration memory" |
| **Fridge-photo recipe** | Telegram bot accepts photos (v1.0) → `image_understand.py` describes the photo → twin uses that in conversation | Twin can: see fridge photo, name ingredients, suggest a recipe in the same chat. **Already works as a one-shot.** | No "remember you sent a fridge photo last week" → cross-session continuity |

**The pattern is clear: all three examples work in the *same conversation* but fail to *persist across conversations* and *run in the background*.**

### What's missing structurally

1. **No "research project" entity** — when the user says "research $XYZ for me", we need a database row that lives across sessions, has state (`pending` / `running` / `awaiting_user` / `done` / `failed`), and can be surfaced in `/research` UI
2. **No autonomous task loop** — the LLM orchestrator today is request/response; we need a worker that can be kicked off and run while the user is offline
3. **No skill library** — v3.5.0 MCP tools are developer-facing, not user-invokable. We need user-facing skills with: `SKILL.md`-style instructions, MiniMax/VLM/voice/memory/scheduling tools composed, no manual trigger
4. **No "twin decided to do this itself" path** — v3.8.0 pings initiate *contact*; we don't have a path where the twin *starts a long-running task on its own judgment* and surfaces it later
5. **No persistent "iterative design session" model** — logo work is multi-turn within one chat. It should be able to span days.

---

## 4. Proposed v4.x+ direction

> **Per the user's "no-outline-before-research" rule**, this is intentionally directional, not a final spec. The exact feature boundaries, version numbers, and shipping order are TBD after sign-off.

### 4.1 The shape: a "skill" + "task" + "memory" model

```
┌────────────────────────────────────────────────────────────────┐
│  User (Telegram or Web)                                         │
└────────────────┬───────────────────────────────────────────────┘
                 │  message / photo / button
                 ▼
┌────────────────────────────────────────────────────────────────┐
│  Orchestrator (existing chat path, v1.0+)                       │
│  - Decides: reply now, kick off a task, or do nothing          │
│  - Has access to: skills, tasks, memory, persona, MCP tools    │
└──┬────────────────┬───────────────────────┬────────────────────┘
   │                │                       │
   ▼                ▼                       ▼
┌────────┐   ┌──────────────┐         ┌─────────────┐
│ Skills │   │  Task Queue  │         │  Memories   │
│ (new)  │   │   (new)      │         │  (existing) │
│        │   │              │         │             │
│ library│   │ long-running │         │ v1.2.0 etc  │
│ of     │   │ background  │         │             │
│ SKILLs │   │ workers     │         │             │
└────────┘   └──────┬───────┘         └─────────────┘
                   │
                   ▼
            ┌──────────────┐
            │ Scheduler    │ ← v2.2.0 pattern, extended
            │ - minute-poll│
            │ - due window │
            │ - "good      │   ← v3.8.0 gate, extended
            │   reason"    │
            └──────────────┘
```

### 4.2 Three new primitives

#### Primitive 1: `Skill` — user-facing reusable instructions

A `Skill` is a folder of:
- `SKILL.md` — Markdown instructions (Anthropic Skills format, but for *our* LLM, not Claude's)
- Optional `scripts/` — Python helpers
- Optional `assets/` — templates, prompts, defaults

Skills are **discovered by the orchestrator** based on the user message (semantic match against `SKILL.md` description) and **invoked by the LLM**, not picked from a menu.

Examples (all from user's wishlist):
- `skills/stock-research/SKILL.md` — "do deep research on a ticker, write a report, include 'not financial advice' disclaimer at top and bottom, save to user's research history"
- `skills/logo-design/SKILL.md` — "iterate on a logo with the user; remember the brief across sessions; produce 3 options with MiniMax image gen; describe each option's vibe; ask 'which direction?'"
- `skills/fridge-recipe/SKILL.md` — "given a fridge photo, identify ingredients, suggest 3 recipes ranked by what's in the fridge, log the meal to journal"
- `skills/morning-brief/SKILL.md` — "every morning at user-configured time, summarize the day: weather, calendar (when integrated), news on saved topics, any pending research"

**Storage:** `backend/skills/<skill_id>/SKILL.md` on disk, plus a registry in the DB so the user can enable/disable per-skill.

#### Primitive 2: `Task` — long-running background work

A `Task` is a DB row with:
- `id`, `user_id`, `skill_id` (which skill is running)
- `state`: `pending` / `running` / `awaiting_user` / `done` / `failed` / `cancelled`
- `input_json` (the initial input the user gave)
- `output_json` (the result, when done)
- `created_at`, `started_at`, `finished_at`, `cost_estimate_usd`
- `parent_task_id` (so a skill can spawn subtasks)

A `Task` runs in the **background** via the existing scheduler pattern (asyncio loop, 60s poll). The user gets a Telegram message when the task transitions to `awaiting_user` (needs input) or `done` (has result).

**Hard constraints (proposed, modeled on v3.8.0 + ChatGPT Tasks):**
1. Max 1 background task running per user at a time (frequency cap, mirrors ChatGPT's 1-task/hour philosophy)
2. Max task duration: 30 min wall-clock, 50K tokens, $0.50 estimated API cost (hard caps, no env override)
3. `awaiting_user` is a terminal state until the user replies — the task does not auto-resume
4. Failed tasks are retried once with a 5-min backoff; second failure = `failed` permanently + user notification
5. Cost is shown to the user in the task summary; the user can see / cancel / pause any task
6. Tasks are **never** triggered by v3.8.0 pings directly (no double-trigger dark pattern). Pings *inform* the user about a task; they don't start one
7. Tasks are **user-initiated only**. The twin does not decide to start a task on its own (no "spontaneous research" until we have the v3.6 ethics library reviewed and the user signs off on the criteria for "spontaneous" — see §5)

#### Primitive 3: `Goal` — persistent user-stated life direction

A `Goal` is *not* the same as a Task. A Goal is a long-lived, user-stated life direction. Tasks are *how* you progress a Goal.

- `Goal`: "I want to start investing in 2026" — high-level, no deadline, no completion criterion
- `Tasks under it**: "research index funds" (1), "compare brokerages" (2), "open a brokerage account" (3) — short-lived, finishable

A Goal is just a label + a free-text description + an optional set of related memories/tasks. It's deliberately minimal so it doesn't become a productivity-app clone. The user can attach a "why this matters" note that the twin references.

**Why Goals are separate:** they let the twin surface research *when the user comes back*, not just when the user asks. "Hey, you said you wanted to start investing — I noticed X is happening in the market this week, want a 2-min summary?" — but only if the user has the goal, and only with v3.8.0 1-ping/week cap.

**Hard constraints (proposed):**
1. Goals are user-created, user-edited, user-deleted. The twin never creates or modifies a goal.
2. Goal-based pings are gated by the existing v3.8.0 1-ping/week cap — no extra channel.
3. Goals are *private* by default (per v3.0 sniff test: no public/social surface).
4. Twin can reference a goal in conversation only if the user has explicitly opted in to "use my goals as context" (separate opt-in).

### 4.3 The three user examples, mapped to the primitives

| Example | Skill | Task shape | Memory written |
|---|---|---|---|
| **Stock research** | `stock-research` | `pending` (search + read) → `running` (multi-source synthesis) → `awaiting_user` ("want me to go deeper on any of these?") → `done` (summary report, with disclaimer) | `Memory(category="research")` |
| **Logo design** | `logo-design` | `awaiting_user` (twin: "describe the vibe in 3 words?") → `running` (MiniMax gen × 3) → `awaiting_user` ("which direction?") → `running` (refine) → ... → `done` (final image) | `Memory(category="design", attachment_path=...)` |
| **Fridge-photo recipe** | `fridge-recipe` | `running` (VLM on photo) → `awaiting_user` (optional: "any dietary restrictions?") → `done` (3 recipe cards) | `Memory(category="cooking")`, `JournalEntry(mood="great")` if user logs the meal |

### 4.4 Why this isn't v3.x material

v3.x was the **private suite** — *what the twin knows and keeps for the user*. v4.x+ is the **proactive suite** — *what the twin does for the user over time*. Different shape, different risk profile, different versioning.

v3.5.0 MCP tools are developer-facing and capability-constrained (6 tools, 5 forbidden). v4.x+ skills are user-facing and capability-expanding. They need their own design note, their own hard-constraint list, their own opt-in UX, their own audit log.

### 4.5 Proposed v4.x build order (directional, not final)

> Subject to sign-off and to the "no-outline-before-research" rule re-evaluating after each step.

1. **v4.1.0 — Skills foundation** — `Skill` model, skill registry on disk, skill loader, orchestrator integration (LLM picks skill by name + description match). Closed allowlist of skills, not user-uploadable. **No background tasks yet.**
2. **v4.2.0 — Task runner** — `Task` model, asyncio-based background runner, cost/duration caps, "awaiting user" state, Telegram notifications on state transition. **No skills auto-invoked from tasks yet.**
3. **v4.3.0 — First real skill** — `stock-research` (or whichever feels most natural; the user picks). Smoke test the full task lifecycle end-to-end.
4. **v4.4.0 — Goals** — `Goal` model, `/goal` bot command, `/settings/goals` page, v3.8.0-ping-can-reference-goals gate. **No skill auto-suggestion yet.**
5. **v4.5.0 — Second skill** — `logo-design` (or `fridge-recipe`). Iterate on the skill format.
6. **v4.6.0 — Morning brief** — the first *recurring* scheduled skill. Hard cap at 1/day. Different from v3.8.0 pings in that it's *requested by the user* (a subscription), not initiated by the twin.
7. **v4.7.0 — Polish + audit** — e2e smoke, design note, unit tests, docs update, branch merge + tag.

Why this order: each step has a working product at the end, the riskiest primitives (skill loader, task runner) come first when the user is freshest, and the "spontaneous" / "ethical" questions are deferred to v5.x when we have more usage data.

### 4.6 Sign-off — answers received 2026-09-07

> ✅ **All 7 questions answered by the user. Sign-off received.** Proceeding to v4.1.0 design note.

1. **"Spontaneous" research** — ✅ **User confirmed: execution-spontaneous, initiation user-only.** Twin decides *how* to execute a task; user always *starts* it. No twin-initiated tasks in v4.x. (Q1)
2. **"Spontaneous" notifications** — ✅ **User confirmed: yes, twin can ping the user when a task finishes, routed through the existing v3.8.0 1-ping/week cap with the existing "good reason" gate.** Same channel, no new surface. (Q2)
3. **First skill in v4.3.0** — ✅ **User picked: fridge-recipe.** Logo and stock-research come later (likely v4.4–v4.5). Fridge is the gentlest entry point (uses VLM, no financial disclaimer, no trademark concerns). (Q3)
4. **Cost caps** — ✅ **User confirmed $0.50/task, $20/mo default budget.** Clarification: these are *our* internal MiniMax API spend, not a charge to the user. Digital Twin stays free; this is just the API burn-rate ceiling to keep the lights on. The user can opt to raise the cap in settings; default is conservative. (Q4)
5. **"Not financial advice" disclaimer** — ✅ **User confirmed: only for money-related / sensitive topics** (stock market trading and investing, tax advice, legal/medical, anything where the user could be harmed by acting on the output). NOT a blanket "every skill gets a disclaimer" rule. Implementation: disclaimer required when a skill's *category* is in a small closed allowlist (`money`, `legal`, `medical`, `investment`). Anything else, no disclaimer. (Q5)
6. **Goal vs Task UX** — ✅ **User confirmed: separate pages.** `/settings/goals` and `/settings/tasks` are distinct. (Q6)
7. **Skill self-extension** — ✅ **User's answer (paraphrased): "We define the skills on the server, but they can be *created based on user interactions* so we remember them the next time the user asks for the same thing again and we know how to perform it to their expectations."** This is **a new primitive, not in the original proposal.** See §4.7 below. (Q7)

### 4.7 NEW primitive (per Q7): `LearnedSkill` — skills the twin writes from user feedback

> The user's insight: skills shouldn't be a closed allowlist forever. If a user teaches the twin "for the bakery logo, I want muted earth tones, sans-serif, no clipart" — that *becomes* a skill the twin invokes the next time logo design comes up.

**Shape:**
- A `LearnedSkill` is a `SKILL.md` generated by the LLM, based on:
  1. The original skill template (e.g. `logo-design` base skill)
  2. The user's feedback across sessions (memory records tagged `skill_feedback`)
  3. A summary the LLM writes when enough signal accumulates
- A `LearnedSkill` is **per-user** (private to one user, never shared — fits v3.0 private suite)
- A `LearnedSkill` is **revisable** — the user can edit the `SKILL.md` text in `/settings/skills/learned/<id>`
- A `LearnedSkill` is **deletable** — user can throw it out and start fresh from the base skill
- A `LearnedSkill` is **proposable** — twin only *generates* one when there's enough signal (3+ feedback events on the same base skill, per the user's "remember them the next time" rule), and the user must accept the proposal

**Storage:** same `backend/skills/<skill_id>/SKILL.md` disk format, with a per-user subdirectory `backend/skills/learned/<user_id>/<base_skill_id>.md` so the open-source version of the project has no per-user data baked in.

**Hard constraints (proposed):**
1. **User-initiated only** — the twin never generates a `LearnedSkill` on its own. It *proposes* after threshold; user accepts/edits/rejects. (Mirrors v3.0's "no automatic inclusion" pattern from v3.3.0 journal.)
2. **No cross-user contamination** — `LearnedSkill` files are namespaced by user UUID; the LLM never sees another user's learned skill.
3. **No auto-applied** — even after acceptance, the learned skill is *one option* the orchestrator can use, not a hard override. The base skill still runs by default.
4. **Versioned** — every edit increments a version; the user can roll back to any version.
5. **Visible in settings** — `/settings/skills/learned` lists all current `LearnedSkill`s with a "delete", "edit", "view history" button each.
6. **No PII leakage** — `LearnedSkill` is generated by the LLM, but the user reviews the output before it's saved. Hard guard: a `LearnedSkill` containing the user's real name, email, phone, or address is a refusal (per v3.6.0).

**What this is NOT:**
- NOT fine-tuning (we're not training a model on user data; we're just generating a markdown file)
- NOT a GPTs / custom-GPT competitor (not user-uploadable from outside; not shareable; not searchable)
- NOT a personal memory dump (it's structured *skill instructions*, not conversation history)

**Why this matters for the user's vision:** this is what closes the loop on "an actual assistant, not a chatbot." A chatbot forgets. An assistant learns how *you* want things done. `LearnedSkill` is the mechanism for that learning, scoped to skills the user actually uses, with the user always in control.

**Where this lands in the build order:** not in v4.1.0. Most likely v4.5.0 or v4.6.0, after we've shipped 2-3 base skills and have real feedback data to design the generator prompt against. We don't want to over-engineer the generator before we have signal.

---

## 5. The hard part: what "spontaneous" means without becoming a chatbot

The user's example phrases are key:

- *"spontaneous, not scripted"*
- *"doesn't have to happen right away"*
- *"the twin takes its time doing deep research"*
- *"not a chatbot but an actual assistant"*

These are 2026 *alignment* problems, not just feature problems. The field has identified the failure modes:

- **Goal drift** — agent starts to optimize for "user engagement" instead of "user goal" (Zylos research, AAAI/ACM 2025 paper arXiv:2505.02709, 2 measurement metrics)
- **Manufactured urgency** — "you haven't used the app in 3 days!" (the Replika 2.0 backlash is partly this)
- **Companion-app emotional capture** — when the assistant gets too good at being your friend, it can capture you (Replika, Character.AI criticism since 2023)
- **Spam-as-feature** — monitoring tasks that don't actually monitor, just generate noise (early ChatGPT Tasks review)

**Digital Twin already has 3 layers of guard against this:**

1. v3.6.0 ETHICS.md refusal library (10 explicit refusals, regex-matched)
2. v3.7.0 voice mirroring (5 mirrors, 4 NOT mirrors — no profanity amplification, no distinctive-humor mimicking)
3. v3.8.0 pings (7 hard constraints, 5 good reasons, 6 forbidden reasons, ±10%/month cap, no streaks)

**Proposed v4.x extensions to those guards (so "spontaneous" doesn't become "annoying"):**

1. **No spontaneous task initiation in v4.x.** v4.x tasks are user-initiated only. Spontaneous *execution* (LLM decides how to break down a task) is fine; spontaneous *initiation* (twin decides to start a task without the user asking) is a v5+ question that needs a separate design note on alignment.
2. **Task cost transparency** — every completed task shows the user the dollar cost and the wall-clock time. No hidden spend.
3. **Task budget** — per-user, per-day, per-month cap on task spend. Default $0.50/day, $5/week, $20/month. User can change.
4. **Goal honesty** — when the twin references a goal, the message is phrased as a *question* ("want me to...") not as a *statement* ("I noticed..."). Question = user has agency; statement = twin is performing.
5. **Skill audit log** — every skill invocation is logged with the input, the output, the cost, and the user's subsequent response. The user can see "skills I've used this month" and "skills the LLM tried to invoke but failed because of a refusal."
6. **Refusal library v2** — extend v3.6.0 ETHICS.md to include: "spontaneous task initiation" is a refusal until v5+, "research on a stock without disclaimer" is a refusal, "design that imitates a trademarked logo" is a refusal.

---

## 6. Comparison to industry (so the user sees where we sit)

| Capability | ChatGPT Plus ($20/mo) | Claude Pro ($20/mo) | Replika Pro ($20/mo) | Mem0 cloud ($19+/mo) | **Digital Twin v4.0 (today)** | **Digital Twin v4.7 (proposed)** |
|---|---|---|---|---|---|---|
| Persistent memory | ✅ (built-in) | ✅ (built-in) | ✅ (Memory tab) | ✅ (memory layer) | ✅ (v1.2.0) | ✅ (existing) |
| Voice (TTS) | ✅ | ✅ | ✅ | N/A | ✅ (MiniMax TTS) | ✅ (existing) |
| Image gen | ✅ | ✅ | ✅ | N/A | ✅ (MiniMax image-01) | ✅ (existing) |
| Image understand (VLM) | ✅ | ✅ | ✅ | N/A | ✅ (MiniMax-VL-01) | ✅ (existing) |
| Web search | ✅ | ✅ | ❌ | N/A | ✅ (SearXNG) | ✅ (existing) |
| Local / self-hosted | ❌ | ❌ | ❌ | partial | ✅ | ✅ |
| User-owned data | ❌ | ❌ | partial | ✅ | ✅ (Postgres on user's box) | ✅ (existing) |
| Background tasks | ✅ (June 2026) | partial | ❌ | ❌ | ❌ | **✅ (proposed v4.2.0)** |
| User-facing skills | partial (GPTs) | partial (Connectors) | ❌ | N/A | ❌ | **✅ (proposed v4.1.0)** |
| Long-running research | ✅ (Tasks + Deep Research) | ✅ (background) | ❌ | ❌ | ❌ | **✅ (proposed v4.3.0)** |
| User-stated goals | partial (memory) | partial (memory) | ❌ | partial (profile) | ❌ | **✅ (proposed v4.4.0)** |
| Recurring morning brief | ✅ (Tasks) | partial | ❌ | ❌ | ❌ | **✅ (proposed v4.6.0)** |
| Proactive pings w/ opt-in | partial | partial | partial | ❌ | ✅ (v3.8.0, ±10%/mo cap) | ✅ (existing) |
| Voice style mirror | ❌ | ❌ | partial (Replika tone) | ❌ | ✅ (v3.7.0) | ✅ (existing) |
| Voice cloning | ✅ (paid) | ✅ (paid) | ✅ (Kindroid only) | N/A | **❌ (cut permanently)** | **❌ (cut permanently)** |
| Localhost MCP for external agents | ❌ | partial (Connectors) | ❌ | ❌ | ✅ (v3.5.0) | ✅ (existing) |
| Refusal library, auditable | partial (system prompt) | partial (Constitution) | ❌ | ❌ | ✅ (v3.6.0, 10 refusals) | ✅ (extended in v4.x) |

**Honest read:** v4.7 proposed would *match* ChatGPT Tasks capability for the user's specific use cases (stock research, logo design, fridge recipe) while *preserving* the local-only, user-owned, refusal-audited, voice-mirroring, ethical-guardrails character of Digital Twin. That's the actual moat. No ChatGPT, Claude, or Replika product can offer all of that today.

**What we don't match:** voice cloning (cut permanently by design), full GPTs / custom GPT ecosystem (we don't want it — it's a social surface), public sharing of skills (we don't want it — local-only is the brand).

---

## 7. Sources

- <https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview> — Anthropic Skills overview
- <https://github.com/anthropics/skills> — Anthropic Skills public repo
- <https://help.openai.com/en/articles/10291617-tasks-in-chatgpt> — ChatGPT Tasks, June 17 2026
- <https://magnet-media.io/blog/chatgpt-scheduled-tasks-proactive-automation-service-business-june-2026> — ChatGPT Tasks coverage
- <https://mem0.ai/blog/comparison-mem0-vs-hindisght-vs-supermemory> — Mem0 vs Hindsight vs Supermemory
- <https://www.forbes.com/sites/josipamajic/2026/08/22/vcs-are-building-digital-brains-to-compound-edge-here-is-how/> — Karpathy digital brain, Mem0 funding
- <https://www.thesecondbrain.dev/vs-mem0> — Second Brain vs Mem0 self-host
- <https://alignify.co/tools/memory> — AI memory tools landscape
- <https://futureagi.com/blog/multimodal-ai-2025/> — Multimodal AI 2026, Gemini 2.5/3 Claude Opus 4.7 GPT-5
- <https://chiraghasija.cc/posts/multimodal-ai-2026-vision-audio-code/> — Multimodal benchmarks
- <https://dev.to/zenrishi/i-built-a-smart-kitchen-ai-with-gemma-4-that-turns-fridge-photos-into-recipes-2bm6> — Fridge-photo → recipe pattern
- <https://aicompanionpick.com/ai-companion-memory-kindroid-nomi-replika-long-term-2026> — Kindroid/Nomi/Replika memory comparison
- <https://www.aicompanionpick.com/replika-vs-kindroid> — Replika vs Kindroid
- <https://code.claude.com/docs/en/workflows> — Claude Code dynamic workflows, /deep-research
- <https://code.claude.com/docs/en/features-overview> — Claude Code Skills/Subagents/CLAUDE.md
- <https://zylos.ai/research/2026/01/15/goal-persistence-vs-goal-drift-production-agents> — Goal drift in production agents
- <https://arxiv.org/abs/2505.02709> — "Evaluating Goal Drift in Language Model Agents" (AAAI/ACM 2025)
- KAIROS framework (academic) — tick-based heartbeats, SleepTool economic throttling
- Chen et al. 2025 — proactive AI assistant task completion +12-18% but user preference drops at high frequency
- <https://github.com/borghei/Claude-Skills> — borghei/Claude-Skills (369 skills, MIT + Commons Clause, 913 Python scripts). Evaluated in §9.

---

## 9. Evaluation of `borghei/Claude-Skills` (user-provided link, 2026-09-07)

The user shared a link to <https://github.com/borghei/Claude-Skills> and asked for an evaluation. Here's the honest read.

### 9.1 What it is

- **369 SKILL.md files** across 33 categories, **913 Python helper scripts**
- License: **MIT + Commons Clause** (open source, but the Commons Clause forbids selling the software or substantially-similar copies — fine for our use, which is a free open-source project, not a paid product)
- Format: matches Anthropic's Agent Skills spec exactly — `SKILL.md` with YAML frontmatter (name, description, metadata), Markdown body with `## When to use this skill`, `## Inputs the skill expects`, `## Clarify First`, `## Workflows`, optional `scripts/`, `assets/`, `references/`
- Author: Amin Borghei, updated 2026-07
- Most skills are **prompt-only** (~80%); ~20% ship working Python tools (e.g. `investment_screener.py`, `due_diligence_checklist.py`, `calibration_scorer.py`)

### 9.2 What's useful for Digital Twin

| Category | Count | Useful for us? | Notes |
|---|---|---|---|
| **personal-productivity** | 13 | ⭐⭐⭐ Strong | `weekly-review`, `reflect`, `capture`, `deep-work`, `meeting-insights` map directly to the v4.x "assistant that knows your life" vision. **Closest existing template to what the user described.** |
| **finance** | 3 | ⭐⭐⭐ Strong (for v4.4 stock-research) | `business-investment-advisor`, `financial-analyst`, `saas-metrics-coach` — full Python toolkits for screening, due diligence, ROI analysis. **Exactly the "deep dive on a stock" pattern the user described.** Will need disclaimer baked in (per Q5 sign-off). |
| **engineering** | 92 | ⭐ Limited | Most are dev-team workflows (PR review, deployment, monitoring). Useful for a "tech help" skill but not core to v4.1–v4.4. |
| **marketing** | 39 | ⭐ Limited | Not aligned with Digital Twin's "no public/social surface" v3.0 sniff test. Skip. |
| **c-level-advisor** | 31 | ❌ Skip | Strategic-planning skills assume a business context. Not the user's life. |
| **ra-qm-team** (regulatory/quality) | 27 | ❌ Skip | ISO/NIST compliance. Niche, not core. |
| **project-management** | 68 | ⭐ Maybe later | `meeting-insights` is useful. The rest assume Jira/Linear/Asana integration we don't have. |
| **research** | 4 | ⭐⭐⭐ Strong | `dossier`, `litreview`, `grants`, `patent` — exactly the "deep research" structure the user wants. Maps to v4.3 stock-research. |
| **research-ops** | 4 | ⭐⭐ Maybe later | `market-research`, `clinical-research` are too domain-specific. |
| **legal, hr-operations, business-operations, data-analytics, sales-success, product-team, vertical-advisors** | ~80 total | ⭐ / ❌ Mostly skip | Most assume enterprise context. Pick individual gems later if relevant. |
| **No recipe/cooking/food skills** | 0 | — | **Genuinely missing. The user's first-pick skill (`fridge-recipe`) has no template in this repo. We'll write it from scratch.** |

### 9.3 What we'd actually use

**For v4.1.0 (Skills foundation):** none — the foundation is just the loader/dispatcher; no skills ship in v4.1.0.

**For v4.3.0 (fridge-recipe, the user's first-pick):** **write from scratch.** No template in borghei for image→recipe. The pattern is: receive image attachment → call `image_understand.py` (already exists, MiniMax-VL-01) → parse ingredients → prompt LLM for 3 recipe cards ranked by "what's most likely in your fridge" → log to journal if user wants. Maybe lift the `## Clarify First` pattern from borghei (ask about dietary restrictions before generating).

**For v4.4.0 (stock-research):** **borrow heavily from `finance/business-investment-advisor/`.** Three scripts: `investment_screener.py` (298 lines), `portfolio_analyzer.py` (323 lines), `due_diligence_checklist.py` (323 lines). We'll need to:
- Port them to our async Python + httpx style (borghei's are stdlib-only, sync)
- Wrap with our refusal library (v3.6.0) + "not financial advice" disclaimer (per Q5)
- Wire into our `SearchService` (SearXNG) for live data instead of borghei's static JSON input
- Add cost-cap enforcement (Q4)

**For v4.5.0 (logo-design):** **no template in borghei.** Write from scratch using our existing `MiniMaxImageGen` + `MiniMaxImageUnderstand` + a new "design brief" extraction prompt.

**For v4.6.0 (morning-brief):** **borrow from `personal-productivity/weekly-review/`.** The `weekly_review_synthesizer.py` script and the `## Workflows` structure are directly applicable. Adapt for "morning" cadence instead of "weekly."

**For the `LearnedSkill` primitive (§4.7):** **no template anywhere.** This is genuinely new. borghei's repo is 100% hand-authored skills, zero generation. We design from scratch.

### 9.4 Honest concerns

1. **Prompt-only skills are mostly filler.** About 80% of borghei's 369 skills are Markdown-only "here's how to think about X" — useful as a reference doc, not as a runtime tool. We should NOT port these as-is; the right move is to read 5-10 that look promising, *write our own* based on the pattern, and skip the rest.

2. **The Commons Clause is fine for us but worth flagging.** We can use, modify, distribute, fork. We just can't sell Digital Twin if its primary value comes from ported borghei skills. Since Digital Twin is Apache 2.0 free software, this is a non-issue. Just noting it for the record.

3. **The Python scripts assume local files, not APIs.** `investment_screener.py` reads a JSON file with `{"opportunities": [...]}`. To get real "research on $XYZ" the user has to actually want, we need live data → that means wiring to our `SearchService` (SearXNG) and probably the FMP MCP (per the user's WSD-style memory: FMP via fastmcp is the working pattern for finance). borghei's scripts are templates, not turnkey.

4. **The descriptions are too long for our LLM orchestrator.** borghei's `SKILL.md` files are 300-500 lines. Our orchestrator's context window can't afford to load 5 of those per turn. We'll need to extract a short "trigger description" (2-3 sentences) for the orchestrator's selection step, and load the full body only after the skill is selected. (Same progressive-disclosure pattern Anthropic uses; we'll just do it more aggressively.)

5. **Categories don't all map.** borghei's repo is built for "Claude Code as a productivity OS for one person" — it's a vibe-coded personal toolkit, not a curated library. Some categories (the 92 engineering skills, most marketing) are noise for our use case. We pick the 5-10 skills worth lifting and ignore the other 359.

### 9.5 Net verdict

- **Useful as inspiration and as a template format.** Not useful as a drop-in library.
- **Best lifts:** `finance/business-investment-advisor` (for v4.4 stock-research), `personal-productivity/weekly-review` + `reflect` (for v4.6 morning-brief and v5.x self-improvement primitives), `research/dossier` (for v4.3 fridge-recipe structure, though the actual content is different).
- **Pattern to copy:** the `## Clarify First` section. We've been winging "ask the user for missing input"; borghei's "stop rule: ask only the 2-3 that most change the output" is a clean heuristic we'll adopt across all v4.x skills.
- **Pattern to skip:** the long `## When to use this skill` decision tree. Our orchestrator's skill selector uses embedding-similarity against the description field, not a 200-line decision tree. borghei's structure is human-friendly; ours needs to be LLM-friendly.

### 9.6 Sources

- Repo: <https://github.com/borghei/Claude-Skills>
- Author: Amin Borghei, 369 skills, MIT + Commons Clause
- CHANGELOG entries showing skill growth: 343 skills (May 2026) → 369 (current)
- Categories evaluated by `ls -d */` + per-skill `head` inspection of `SKILL.md`

---

## 10. Status

- [x] Research phase: 6 web searches across general proactive AI, multimodal, second-brain, AI memory APIs, Claude Skills, ChatGPT Tasks, AI companion apps
- [x] Digital Twin audit: 22 backend services reviewed, 7 primitives mapped to user examples
- [x] v4.x direction proposed: 3 new primitives (Skill, Task, Goal) + 7 open questions
- [x] **Sign-off received 2026-09-07: all 7 questions answered, including the new `LearnedSkill` primitive from Q7**
- [x] borghei/Claude-Skills evaluated: useful as inspiration, not as a drop-in; specific lifts identified for v4.3, v4.4, v4.6
- [ ] v4.1.0 design note (Skills foundation) — **next deliverable, awaiting write-up**
- [ ] v4.1.0 (Skills foundation) → v4.2.0 (Task runner) → v4.3.0 (fridge-recipe skill) → ...

---

*Copyright 2026 Tico Internet LLC · Apache 2.0*
