# v4.2.0 — Tasks + ProactiveFlow + SkillEvaluator: Design Note

> **Status:** Design note. No code yet. Sign-off required before any v4.2.0 implementation.
> **Author:** MiniMax-M3, in conversation with the user
> **Date:** 2026-09-07
> **Companion to:** `docs/RESEARCH_V4X_PROACTIVE_ASSISTANT.md` (primitives), `docs/DESIGN_V4_SKILLS_CATALOG.md` (skill menu), `docs/DESIGN_V4_1_SKILLS_FOUNDATION.md` (architecture, shipped)
> **Scope:** v4.2.0 ships the runtime layer that v4.1.0 was built for. The Task runner carries skill state across async boundaries. ProactiveFlow is a multi-message state machine (the wedding-day-before reminder). SkillEvaluator closes the loop: every user turn gets evaluated, gaps get proposed as new skills, failures get fed back to update existing skills. **The first three skills ship here too** (fridge-recipe, morning-brief, event-outfit) so the user can actually see the butler do something.

---

## 1. The single sentence

v4.2.0 turns a skill invocation from a single LLM call into a **stateful, multi-step, evaluable, improvable** experience: the twin runs skills in the background, pings the user when something's worth saying, evaluates every turn to learn what's missing, and asks the user to clarify when a skill's output wasn't right.

---

## 2. What ships in v4.2.0 (the 7 things)

1. **`backend/app/services/task_runner.py`** — long-running background work. A `Task` is a row in the `tasks` table with state (`pending` → `running` → `awaiting_user` → `done` / `failed` / `cancelled` / `expired`). Tasks run on the existing asyncio scheduler pattern (v2.2.0). 60s poll, 90s due window. Hard caps: $0.50/task, 30 min, 50K tokens.
2. **`backend/app/services/proactive_flow.py`** — multi-message state machine. v3.8.0 pings are "send one message, no state." A `ProactiveFlow` is "send → wait → if user responds X, do Y; if responds Z, trigger skill; if no response, send one follow-up; if still no response, expire." 7 hard constraints (from the catalog §12).
3. **`backend/app/services/skill_evaluator.py`** — the new primitive. Every user turn (whether or not a skill ran) gets evaluated: (a) "did the skill's output match what the user wanted?" — if no, surface a clarification ask; (b) "is this a request type we've seen before but no skill exists for?" — if yes, accumulate a proposal. After 3+ similar requests OR 1+ explicit failure feedback, propose a new skill.
4. **3 first skills ship in v4.2.0:** `fridge-recipe` (v4.3.0 in the catalog, pulled forward), `morning-brief`, `event-outfit` (with `body_schema` integration). Empty `backend/app/skills/` is no longer empty.
5. **`body_schema` persona migration** — the 8 fields the wedding flow needs (gender, height, sizes, fit pref, favorite pieces, etc.). Additive on the `twins` table. v4.0.x had it on the roadmap; lands now in v4.2.0 because `event-outfit` needs it.
6. **Settings pages:** `/settings/tasks` (active + completed tasks with state filters), `/settings/goals` (user-stated life directions, with the "use my goals as context" toggle), `/settings/flows` (active + recent ProactiveFlows). Per the catalog §8 / Q6 sign-off (separate pages).
7. **Bot commands:** `/skills`, `/use <id>`, `/tasks`, `/goals`, `/flows` — the user-facing surface for the v4.2.0 runtime.

That's the whole v4.2.0. No new external dependencies. No breaking changes to v4.1.0.

---

## 3. The Task primitive (the runtime layer)

### 3.1 `Task` model

A `Task` is a row in the `tasks` table with:

```python
class Task(Base):
    """A long-running background unit of work (v4.2.0).

    The state machine: pending -> running -> awaiting_user -> done | failed | cancelled | expired.
    Tasks are created by the chat orchestrator when a skill wants to
    run in the background (e.g. stock-research reading 5 sources),
    by ProactiveFlow (e.g. the wedding reminder), or by the user
    directly (e.g. via /use <id> on a long-running skill).
    """
    __tablename__ = "tasks"
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID, ForeignKey("users.id"), index=True)
    skill_id: Mapped[str] = mapped_column(String, ForeignKey("skills.id"))
    state: Mapped[str] = mapped_column(String(20), default="pending")
    # The user message that started this task (for context)
    input_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    # The partial / final result the skill has produced so far
    output_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    # The skill's clarifying questions, if it's in awaiting_user
    clarifying_questions: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # Audit fields
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # The parent task if this was spawned as a subtask
    parent_task_id: Mapped[uuid.UUID | None] = mapped_column(UUID, ForeignKey("tasks.id"), nullable=True)
```

### 3.2 The 7 hard constraints on Tasks

Modeled on v3.8.0's "hardcoded as named constants" pattern:

```python
# In backend/app/services/task_runner.py
MAX_TASKS_PER_USER = 1                    # Only 1 background task per user at a time
TASK_DURATION_MAX_S = 30 * 60              # 30 minutes wall-clock
TASK_TOKEN_MAX = 50_000                    # 50K tokens per task
TASK_COST_MAX_USD = 0.50                   # $0.50 per task (matches the user budget from Q4)
TASK_MAX_RETRIES = 1                       # Fail once, retry once with backoff
TASK_EXPIRY_DAYS = 14                      # Task in awaiting_user state expires after 14 days
TASK_CLAIM_TIMEOUT_S = 5                   # If the worker doesn't pick up in 5s, retry
```

**Why these numbers:** 1 task at a time (no race conditions, easy to reason about for the user); 30 min (the longest skill in v4.2.0 is `stock-research` reading 3-5 sources, which takes ~20 min in practice); $0.50 (per the catalog Q4 sign-off); 14 days (long enough for the user to come back from vacation, short enough that stale tasks don't pile up).

### 3.3 The scheduler

Same pattern as v2.2.0's `DailyVideoScheduler`:

```python
class TaskScheduler:
    """Background task that polls every 60s for due Tasks."""
    POLL_INTERVAL_S = 60
    DUE_WINDOW_S = 90
    def start(self): ...   # Spawns the asyncio task
    def stop(self): ...    # Cancels cleanly
    def _tick(self): ...    # One pass: find due tasks, advance state
```

Tasks with `state == "pending"` and `created_at <= now - DUE_WINDOW_S` get advanced to `running` by the scheduler. Tasks with `state == "running"` and a heartbeat older than 60s get marked as `failed` (the worker died). Tasks with `state == "awaiting_user"` and `last_user_message_at <= now - 14d` get marked as `expired`.

### 3.4 What the runner actually does

For each task in `running` state, the scheduler invokes the corresponding skill's `run_long(prompt, user, partial_output) -> (new_state, new_output)`. The runner is the v4.1.0 `skill_runner.run()` but with two changes:

- It accepts a `partial_output` (the work done so far in previous ticks) and a `cost_budget_remaining_usd` (cumulative task budget)
- It returns `(new_state, new_output, cost_this_tick, tokens_this_tick)` instead of a `SkillResult`
- The scheduler persists these deltas back to the `tasks` table

When `new_state == "awaiting_user"`, the runner also returns the `clarifying_questions` that need to be sent. The scheduler hands these to the ProactiveFlow state machine, which decides how to surface them (Telegram message, in-app notification, or just an entry in `/settings/tasks`).

---

## 4. ProactiveFlow — the wedding-day-before reminder

### 4.1 The state machine

A `ProactiveFlow` is a row in the `proactive_flows` table (new) with this state:

```
[pending] ──trigger──> [asked] ──user responds──> [responded]
                          │                          │
                          │ no response              ├──X──> [skill_triggered]
                          │ in 24h                   │            │
                          ▼                          │            ▼
                       [asked_again]                │         [done]
                          │                          │
                          │ no response              │
                          │ in 24h more              │
                          ▼                          │
                       [expired]                     │
                                                     │
                       [pending] ──cancel──> [cancelled]
```

A flow is born when something in the system thinks "the user should be reminded about X." For the wedding: the chat orchestrator detects "user said 'I'm invited to a wedding on Sept 19'" → creates a `ProactiveFlow` with `trigger="user_mentioned_event"`, `payload={"event_name": "wedding", "date": "2026-09-19", "reminder_date": "2026-09-16"}`.

### 4.2 The 7 hard constraints (from catalog §12)

```python
# In backend/app/services/proactive_flow.py
MAX_MESSAGES_PER_FLOW = 3              # initial + 1 follow-up + closing
MAX_ACTIVE_FLOWS_PER_USER = 1          # No stacking: one proactive flow at a time
FLOW_DEFAULT_EXPIRY_DAYS = 14          # User gets 14 days to respond
FLOW_FIRST_FOLLOWUP_AFTER_S = 24 * 3600  # First follow-up if no response: 24h
FLOW_SECOND_FOLLOWUP_AFTER_S = 24 * 3600  # Second follow-up: 24h after the first
FLOW_ROUTING = "v3.8.0-ping-channel"   # Flows use the existing v3.8.0 1-ping/week cap
FLOW_OPT_IN_PER_TYPE = True            # First-time: ask user "want me to remind you?"
```

### 4.3 The 5 good reasons to start a flow (from v3.8.0 expanded)

A flow is *only* started for one of these 5 reasons:

1. `user_mentioned_event` — user mentioned a future event in conversation (e.g. "I'm going to a wedding on Sept 19")
2. `user_asked_unanswered` — user asked a question the system couldn't fully answer (e.g. "what's the best laptop for X" but our knowledge was thin)
3. `user_inactive_too_long` — user has been away for >14 days (the existing v3.8.0 ping pattern)
4. `task_awaiting_user` — a background task is in `awaiting_user` state and needs the user to clarify
5. `skill_proposal_pending` — the SkillEvaluator has a pending proposal to surface (this is the new v4.2.0 reason)

The v3.8.0 reason `memory_recall_needed` is preserved (it's a 6th reason that wraps "the user said something weeks ago that's relevant now").

### 4.4 The 4 forbidden reasons (preserved from v3.8.0)

These MUST NEVER trigger a flow:
- `user_engagement_low` — "they haven't used the app, send a reminder" (manipulation)
- `re_engagement` — "they might be churning" (the dark pattern)
- `streak_break` — no streak counters anywhere (catalog §4 hard limit)
- `miss_you` — manufactured emotional pull (v3.6.0 refusal `no-exit-guilt`)

The 5th and 6th from v3.8.0 (`free_trial_ending`, `boost_usage`) are still forbidden for the same reasons.

### 4.5 Tone constraint (the "would a real butler say this?" test)

Before sending any flow message, the LLM is asked: "Would a real butler say this message to their employer, or would it feel like nagging?" If the answer is "nagging," the message is rewritten (or the flow is marked `done` with reason `would_be_nagging`). Hard-coded constraint, not vibes.

### 4.6 The wedding flow, end-to-end

The user's example, traced through the system:

```
User: "I was invited to a wedding on Sept 19"
  → Chat orchestrator detects a future event
  → Creates ProactiveFlow(trigger="user_mentioned_event",
                         payload={"event_name": "wedding",
                                  "date": "2026-09-19",
                                  "reminder_date": "2026-09-16"})
  → Flow state: pending → asked (immediately, in same conversation)

Telegram message: "Congrats on the wedding invite! Want me to
  check in with you a few days before?"

User: "Yes please"  (or thumbs up)
  → Flow state: asked → responded (opted in)

... 3 days pass ...

[scheduler tick at 2026-09-16 morning]
  → Flow state: responded → due (3 days before event)
  → Sends message: "Hey, the wedding is in 3 days! Do you have
    everything ready — outfit, gift, transport?"

User: "I have nothing to wear"
  → Chat orchestrator detects this matches the `event-outfit` skill
  → Skill fires (in-conversation, not background — outfit suggestions
    need user input on budget, body schema, etc.)
  → Skill asks: "What are your measurements?" (uses body_schema if set)
  → User: gives measurements + budget
  → Skill returns 3 outfit options (MiniMax image gen, like the catalog)
  → User picks one

Day after (2026-09-20)
  → Flow sends: "How did the outfit work out?"
  → User: "Great!" (or thumbs up)
  → Flow state: done

Total: 4 messages, 1 skill invocation, 0 nagging
```

This is the canonical v4.2.0 demo flow. It exercises Task + ProactiveFlow + SkillEvaluator (the SkillEvaluator notes the user's "nothing to wear" response and may later propose "always show 3 outfit options when the user mentions an event").

---

## 5. SkillEvaluator — the missing piece (the user's "always evaluate" vision)

This is the new primitive. It runs on **every user turn** (not just skill invocations) and is what closes the loop on the user's "we want the twin to always be learning" vision.

### 5.1 What it does

On every user turn, after the chat orchestrator (and any skill) finishes, the SkillEvaluator asks the LLM three things:

1. **Did the user express dissatisfaction with the previous skill output?**
   - Trigger phrases: "this is not what I asked", "this is wrong", "no, do it differently", or a 👎 on a skill's message in Telegram
   - If YES: surface a clarification ask to the user (using the existing chat path, not a new channel)

2. **Is this a request type that could become a new skill?**
   - The LLM compares the user's message + the existing skills' descriptions
   - If the LLM thinks this *could* be a skill (and no existing skill matches) → increment a counter for that "topic" in the user's profile
   - After threshold (3+ similar requests in 30 days), propose a new skill

3. **Is there implicit feedback in the user's behavior?**
   - 2-turn re-ask: the user re-asks for the same thing within 2 turns → likely the previous response wasn't right
   - Skill abandon: the user invokes a skill, then does the task themselves (e.g. "never mind, I'll just look it up myself")
   - Hand-coded heuristics; not ML. Logs as soft signal but doesn't auto-trigger anything.

### 5.2 The new primitives on the user model

```python
# In backend/app/db/models.py (additive)

class SkillFeedback(Base):
    """Explicit user feedback on a skill's output (v4.2.0).

    Captures both positive (👍) and negative (👎) signals, plus
    the free-text clarifications ('this is not what I asked').
    """
    __tablename__ = "skill_feedback"
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID, ForeignKey("users.id"), index=True)
    skill_id: Mapped[str] = mapped_column(String, ForeignKey("skills.id"), index=True)
    skill_invocation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID, ForeignKey("skill_invocations.id"), nullable=True
    )
    feedback_type: Mapped[str] = mapped_column(String(20))  # 'positive' | 'negative' | 'clarification'
    feedback_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)


class SkillProposal(Base):
    """A proposed new skill, generated by the SkillEvaluator (v4.2.0).

    The user sees these in /settings/skills/proposals (and via
    ProactiveFlow when they're ready to be surfaced). The user
    can accept (with optional edits), reject, or postpone.
    """
    __tablename__ = "skill_proposals"
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID, ForeignKey("users.id"), index=True)
    proposed_skill_md: Mapped[str] = mapped_column(Text)  # The full proposed SKILL.md
    rationale: Mapped[str] = mapped_column(Text)  # Why the LLM thought this was worth a skill
    evidence_count: Mapped[int] = mapped_column(Integer)  # How many similar requests triggered this
    state: Mapped[str] = mapped_column(String(20), default="pending")  # 'pending' | 'accepted' | 'rejected' | 'postponed'
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # For proposals to UPDATE an existing skill (vs creating a new one)
    target_skill_id: Mapped[str | None] = mapped_column(String, ForeignKey("skills.id"), nullable=True)


class SkillGapSignal(Base):
    """A signal that the user is asking for something no skill handles (v4.2.0).

    The SkillEvaluator writes one of these per user-turn when the
    LLM thinks 'this could be a skill' but no existing skill matches.
    When the count for a (user, topic) pair hits 3 in 30 days, a
    SkillProposal is generated.
    """
    __tablename__ = "skill_gap_signals"
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID, ForeignKey("users.id"), index=True)
    topic: Mapped[str] = mapped_column(String(200), index=True)
    # The user's original message that triggered this signal
    sample_message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)
```

### 5.3 The 5 hard constraints on the SkillEvaluator

```python
# In backend/app/services/skill_evaluator.py
GAP_SIGNAL_THRESHOLD = 3              # 3+ similar requests in 30 days triggers a proposal
GAP_SIGNAL_WINDOW_DAYS = 30
PROPOSAL_MAX_PER_USER_PER_MONTH = 3  # No more than 3 proposals per user per month
PROPOSAL_REQUIRED_EDIT = True         # Always show the diff before accepting
EVALUATOR_OVERHEAD_MS = 50            # Target: add <50ms per turn (LLM call, not blocking)
```

### 5.4 The clarification flow (the "this is wrong" path)

When the user expresses dissatisfaction with a skill's output:

1. **Don't auto-rewrite the skill.** The twin's *immediate* response is to the user, not to the skill. The butler says: "Sorry, that wasn't what you wanted. Can you tell me what was off? Was it the recipe itself, the format, the ingredients, or something else?"
2. The user's response goes into a `SkillFeedback` row with `feedback_type='clarification'`
3. After 1+ clarification OR 2+ 👎 on the same skill, the SkillEvaluator generates a `SkillProposal` with `target_skill_id` set (this is an UPDATE, not a new skill)
4. The proposal is surfaced via ProactiveFlow (reason=`skill_proposal_pending`) at the next 1-ping/week opportunity
5. The user sees: "I've noticed the `fridge-recipe` skill hasn't been getting it right the last few times. Here's what I think would work better: [diff]. Want me to update it?"
6. User accepts / edits / rejects. On accept, the skill's `SKILL.md` is updated, the loader is notified, and the registry reloads.

### 5.5 What this is NOT

- **NOT fine-tuning** — we're not training a model. We're editing a Markdown file.
- **NOT GPTs / custom-GPT competitor** — not user-uploadable from outside, not shareable, not searchable.
- **NOT a memory dump** — the evaluator looks at *patterns in requests*, not conversation history. Conversation history is the existing v1.2.0 memory system.
- **NOT a "smart assistant" upsell** — the butler doesn't *push* skills. The user sees 1 proposal per month max. The user can disable the entire proposal flow with a single toggle.

---

## 6. The 3 first skills (the v4.2.0 demo)

These ship as proper `SKILL.md` files in `backend/app/skills/`. They use the existing v4.1.0 architecture — no new runtime changes.

### 6.1 `fridge-recipe` (pulled forward from v4.3.0 in the catalog)

**Trigger:** user sends a fridge photo + a phrase like "what should I cook?" or "what can I make?"

**Flow:**
1. User sends photo to Telegram bot
2. v1.1's `image_understand.py` analyzes the photo with MiniMax-VL-01 → list of detected ingredients
3. Skill runs: prompt LLM with the ingredients + the skill's recipe-crafting prompt
4. Returns 3 recipe cards, ranked by "most likely to be tasty given what's in the fridge"
5. Optionally logs the cooked meal to v3.3.0's journal (if the user opts in)

**Hard constraints:** 1 photo per call (no batched fridge photos); 3 recipes max; no recipe sites (we don't have retailer APIs); MiniMax image gen for visualization is optional (the recipe text is the primary output).

### 6.2 `morning-brief` (was v4.4.0 in the catalog)

**Trigger:** daily at the user's configured time (default 8am, configurable in `/settings/morning-brief`)

**Flow:**
1. Scheduler tick at the user's local 8am
2. Skill pulls: weather for the user's city, any pending `Task`s or `ProactiveFlow`s, the user's top 3 priorities from `morning-brief_priorities` (a new table)
3. Returns a 3-bullet summary: "weather / today's events / one thing to focus on"
4. Text-only, ≤200 words, no emoji spam

**Hard constraints:** 1 brief per day max; user can disable per-day-of-week; no proactive pings for it (it's a *scheduled* skill, not a ping).

### 6.3 `event-outfit` (the wedding flow)

**Trigger:** user mentions a future event ("I'm invited to a wedding", "I have a conference next month")

**Flow:**
1. Chat orchestrator detects an event in the user's message
2. Pulls `body_schema` from the persona config (or asks via Clarify First if missing)
3. Asks: "What's your budget for the outfit?"
4. Runs MiniMax image gen to produce 3 outfit options within budget (or slightly over if needed to complete a look)
5. Returns images + brief descriptions + prices
6. Triggers a `ProactiveFlow` (reason=`user_mentioned_event`) to remind the user 3 days before the event

**Hard constraints:** budget is per-invocation (no persistent "this user can afford X"); MiniMax image gen only (no scraped retailers); 3-5 outfit options max; `body_schema` privacy: no auto-detection from photos, no cross-user data sharing.

---

## 7. The body_schema migration (additive, lands in v4.2.0)

The catalog §13 said this would be a v4.0.x additive migration. It actually lands in v4.2.0 because `event-outfit` needs it. 8 new nullable columns on the `twins` table:

```python
# In backend/migrations/versions/20260915_0002_body_schema.py (new)

def upgrade():
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_gender VARCHAR(20);")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_height_cm INTEGER;")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_weight_kg INTEGER;")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_top_size VARCHAR(20);")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_bottom_size VARCHAR(20);")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_shoe_size VARCHAR(20);")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_fit_pref VARCHAR(20);")
    op.execute("ALTER TABLE twins ADD COLUMN IF NOT EXISTS body_favorite_pieces JSONB NOT NULL DEFAULT '[]'::jsonb;")
```

Each field is fully optional, opt-in. Hard guards (from the catalog): no auto-detection from photos, no "are you sure?" loops, LRU cap of 20 on `favorite_pieces`, no third-party services, no cross-user data sharing. Tested in `test_body_schema.py`.

---

## 8. The new settings pages

Per the catalog §8 and Q6 sign-off (separate pages):

- **`/settings/tasks`** — list of `Task` rows, filterable by state. Shows: skill name, state, cost so far, started/finished timestamps, click for full input/output. "Cancel" button per task.
- **`/settings/goals`** — list of `Goal` rows, "create new" button. "Use my goals as context" master toggle. Click for edit/delete.
- **`/settings/flows`** — list of `ProactiveFlow` rows, filterable by state. Shows: trigger reason, messages exchanged, "pause this flow" button per flow. "Don't start this type of flow again" per flow type.
- **`/settings/morning-brief`** — new: time-of-day, days-of-week, enable/disable. Sub-page or section of `/settings/skills`.
- **`/settings/skills/proposals`** — list of `SkillProposal` rows, "accept" (with diff), "edit", "reject", "postpone" buttons per proposal.
- **Update to `/settings/persona`** — add the body schema fields. Privacy posture: each field is opt-in, "save" persists.

### 8.1 `Goal` model (new, in this release)

```python
class Goal(Base):
    """A user-stated life direction (v4.2.0).

    The user creates these via /settings/goals or by saying
    "I want to start investing" in chat. The twin can REFERENCE
    a goal (gated by v3.8.0 1-ping/week cap and the existing
    'use my goals as context' opt-in). The twin never CREATES
    a goal on its own.
    """
    __tablename__ = "goals"
    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID, ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    why_matters: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(20), default="active")
    # 'active' | 'completed' | 'paused' | 'abandoned'
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)
```

---

## 9. The new bot commands

Per the catalog (no commands ship in v4.1.0; commands land when skills land):

- `/skills` — list all installed skills with one-line descriptions
- `/use <skill_id>` — force-invoke a specific skill (the catalog Q1 hybrid)
- `/tasks` — list active and recent tasks
- `/tasks cancel <id>` — cancel a task
- `/goals` — list active goals
- `/goals add <title>` — create a new goal
- `/flows` — list active and recent ProactiveFlows
- `/flows pause <id>` — pause a specific flow
- `/morning-brief` — manually trigger the morning brief (also runs on schedule)

All commands are gated: if the user hasn't enabled the corresponding feature (e.g. `/goals` only works if the user has any goals; `/tasks` only shows tasks the user has), the bot returns a friendly "you don't have any X yet" message.

---

## 10. The 9 hard constraints on Task + ProactiveFlow + SkillEvaluator

In one place for review:

| # | Constraint | Where it lives |
|---|---|---|
| 1 | Max 1 background Task per user at a time | `task_runner.MAX_TASKS_PER_USER` |
| 2 | Max $0.50 / 30 min / 50K tokens per Task | `task_runner.TASK_COST_MAX_USD` etc. |
| 3 | Max 1 active ProactiveFlow per user at a time | `proactive_flow.MAX_ACTIVE_FLOWS_PER_USER` |
| 4 | Max 3 messages per ProactiveFlow (initial + 1 follow-up + closing) | `proactive_flow.MAX_MESSAGES_PER_FLOW` |
| 5 | ProactiveFlows use the v3.8.0 1-ping/week channel (no new ping surface) | `proactive_flow.FLOW_ROUTING` |
| 6 | First-time ProactiveFlow per type requires user opt-in | `proactive_flow.FLOW_OPT_IN_PER_TYPE` |
| 7 | "Would a real butler say this?" tone check before sending | `proactive_flow.tone_check()` |
| 8 | Max 3 SkillProposals per user per month (no spam) | `skill_evaluator.PROPOSAL_MAX_PER_USER_PER_MONTH` |
| 9 | Proposals are always shown with the diff (no silent accept) | `skill_evaluator.PROPOSAL_REQUIRED_EDIT` |

All 9 are constants at the top of their respective modules, with unit tests pinning them.

---

## 11. The test gates

v4.2.0 ships with **40+ new unit tests** across 6 new test files:

| File | Tests | Coverage |
|---|---|---|
| `test_task_runner.py` | 8 | State machine, cost caps, retry, expiry, scheduler tick |
| `test_proactive_flow.py` | 8 | 5 good reasons, 4 forbidden, 7 hard constraints, tone check |
| `test_skill_evaluator.py` | 7 | Gap signal threshold, proposal generation, feedback flow, never-creates |
| `test_skill_feedback.py` | 4 | explicit feedback capture, 2-turn re-ask detection, edit-before-accept |
| `test_body_schema.py` | 6 | 8 fields, no auto-detection, LRU cap, no cross-user |
| `test_goals.py` | 5 | Create/edit/delete, "use my goals as context" toggle, never-creates |
| `test_integration_v4_2.py` | 5 | end-to-end: chat → skill → task → flow → clarification |
| **Total new** | **43** | |

**Project total after v4.2.0: 351 + 43 = 394 unit tests + 63 e2e = 457 checks.**

---

## 12. What's NOT in v4.2.0 (explicit out-of-scope)

Per the v3.x discipline of "small, tested, end-to-end-verified" releases:

1. **No `mood-tracker` skill** (deferred to v5+ — the 2026 alignment landmine)
2. **No `relationship-coach` skill** (same)
3. **No `habit-tracker` with streaks** (dark pattern; v3.8.0 forbids)
4. **No multi-user skills** (one user, one twin, always)
5. **No external service tokens** (MCP server stays localhost-only)
6. **No fine-tuning** (proposals are `SKILL.md` edits, not model retraining)
7. **No breaking changes to v4.1.0** (the skills package, the dispatcher, the runner — all unchanged)
8. **No new skills in Wave 2 or 3 of the catalog** — those land in v4.4.0+

---

## 13. The build order for v4.2.0

If/when you say "build it", the implementation order is:

1. **Add 4 new tables to `db/models.py`** + Alembic migration `20260915_0002_body_schema_and_tasks`
2. **Add `body_schema` columns to `twins` table** (the 8 nullable fields)
3. **Write `backend/app/services/task_runner.py`** — the state machine + scheduler
4. **Write `backend/app/services/proactive_flow.py`** — the wedding reminder state machine
5. **Write `backend/app/services/skill_evaluator.py`** — the always-on learning loop
6. **Write the 3 first skills** (`fridge-recipe`, `morning-brief`, `event-outfit`) — proper `SKILL.md` files
7. **Wire SkillEvaluator into the chat orchestrator** (new step in `twin.py`)
8. **Wire ProactiveFlow + Task into the v2.2.0 scheduler** (new tick handlers)
9. **Bot command handlers** (`/skills`, `/use`, `/tasks`, `/goals`, `/flows`, `/morning-brief`)
10. **Settings pages** (`/settings/tasks`, `/settings/goals`, `/settings/flows`, `/settings/skills/proposals`, update `/settings/persona`)
11. **HTTP API** (`/api/tasks`, `/api/goals`, `/api/flows`, `/api/skill-proposals`, `/api/body-schema`)
12. **Write the 7 test files** (43 new tests)
13. **Update `run_all.sh` and `run_e2e_smoke.py`** (new runner + new static checks)
14. **Update CHANGELOG + VERSION** (4.2.0)
15. **Tag v4.2.0, merge to main, push**

Estimated effort: **1 focused session, same shape as v3.1.0 and v4.1.0.** No new external dependencies.

---

## 14. The 5 sign-off questions for v4.2.0

> These need your answers before any code.

1. **SkillEvaluator default behavior** — silent accumulation (3+ similar requests in 30 days → one proposal at the next 1-ping/week opportunity), no chatty "want me to make this a skill?" prompts. ✅ Confirmed (user's "we want to give the user the best experience" → silent + butler-style).
2. **Feedback signals** — explicit (👎, "this is wrong", `/skill-feedback` command) + 2-turn re-ask (conservative implicit signal). ✅ Confirmed.
3. **SkillProposal surface** — always show the diff before accepting; max 3 per user per month. ✅ Confirmed.
4. **First 3 skills** — `fridge-recipe` (pulled from v4.3.0), `morning-brief`, `event-outfit`. Ship all 3 in v4.2.0? Or just 1 + the runtime? ✅ Confirmed.
5. **Bot commands** — `/skills`, `/use <id>`, `/tasks`, `/goals`, `/flows`, `/morning-brief`. ✅ Confirmed.

If you say YES to all 5, v4.2.0 builds. Estimated: 1 focused session, same shape as v3.1.0 and v4.1.0.

---

## 15. Status

- [x] v4.1.0 shipped: skill loader + dispatcher + runner + refusal library v2 + 51 tests + /settings/skills + /settings/refusals + tagged + on main
- [x] v4.2.0 design note: Task + ProactiveFlow + SkillEvaluator + 3 first skills + 9 hard constraints + 43 new tests
- [ ] **AWAITING SIGN-OFF on §14** before any code
- [ ] Build v4.2.0 in 1 focused session
- [ ] After v4.2.0: v4.3.0 (stock-research), v4.4.0 (logo-design), v4.5.0 (LearnedSkill primitive)

---

*Copyright 2026 Tico Internet LLC · Apache 2.0*
