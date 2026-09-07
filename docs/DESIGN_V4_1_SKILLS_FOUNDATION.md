# v4.1.0 — Skills Foundation: Design Note

> **Status:** Design note. No code yet. Sign-off required before any v4.1.0 implementation.
> **Author:** MiniMax-M3, in conversation with the user
> **Date:** 2026-09-07
> **Companion to:** `docs/RESEARCH_V4X_PROACTIVE_ASSISTANT.md` (primitives), `docs/DESIGN_V4_SKILLS_CATALOG.md` (skill menu)
> **Scope:** v4.1.0 ships **architecture only** — skill loader, skill registry, progressive disclosure, skill dispatcher, refusal library v2 (with `emotional-congruence` and `SENSITIVE_DOMAINS`), and the `/settings/skills` page. **No skills ship in v4.1.0.** Skills (`fridge-recipe`, `morning-brief`, `event-outfit`, etc.) ship in v4.3.0 and later.

---

## 1. The single sentence

v4.1.0 turns a `SKILL.md` file on disk into a callable, gated, refusals-checked, test-covered extension of the twin — without modifying the existing chat path when no skill is invoked.

The architecture is **additive**: every existing v3.x feature continues to work, the chat orchestrator gains a single new decision point (the skill dispatcher), and skills themselves are just Markdown + optional Python helpers living under `backend/app/skills/`.

---

## 2. What ships in v4.1.0 (the 6 things)

1. **`backend/app/skills/`** — a new package. Every skill is a subdirectory: `fridge-recipe/SKILL.md`, `morning-brief/SKILL.md`, `event-outfit/SKILL.md`, etc. **Empty in v4.1.0** — the loader works, the registry works, but no skills are installed yet.
2. **`backend/app/services/skill_loader.py`** — loads `SKILL.md` files at startup, validates them, registers them in an in-memory `SKILL_REGISTRY`. Closed allowlist of skills (per the user's Q7 sign-off: server-defined, not user-uploadable).
3. **`backend/app/services/skill_dispatcher.py`** — called by the existing chat orchestrator on every user turn. Decides: *invoke a skill, do nothing, or refuse*. Uses progressive disclosure (see §5).
4. **`backend/app/services/skill_runner.py`** — once a skill is selected, runs it. Reads the skill's `SKILL.md` body into the LLM context, invokes any optional Python helpers, captures the result, and returns it as a structured `SkillResult` for the chat orchestrator to deliver to the user.
5. **Refusal library v2** in `backend/compliance/refusals.py` — extends v3.6.0's 10 refusals to 15, adds the `emotional-congruence` category, and adds the `SENSITIVE_DOMAINS` (money / legal / medical / investment) disclaimer logic.
6. **Settings UI:** `/settings/skills` (list installed skills, enable/disable each, view `SKILL.md`, view invocation history), `/settings/refusals` (audit log, override flags, emotional-congruence opt-out).

That's the whole v4.1.0. Everything else (Tasks, ProactiveFlow, LearnedSkill, Goals, body_schema) is in v4.2.0+.

---

## 3. The skill file format

A skill is a directory under `backend/app/skills/`. Minimum required: `SKILL.md`. Optional: `scripts/`, `assets/`, `references/`, `tests.py`.

### 3.1 `SKILL.md` — the contract

```markdown
---
name: fridge-recipe
version: 0.1.0
description: >
  Suggest 3 recipes from a photo of the user's fridge or pantry. Use when
  the user sends a fridge photo or says "what should I cook?" with a
  photo attached.
category: cooking
tags: [image-input, recipe, meal-planning]
sensitive_domain: null
# sensitive_domain, if set, must be one of: money | legal | medical | investment.
# If set, the orchestrator prepends AND appends the disclaimer.
default_voice_neutral: true
# If true, the LLM uses the neutral persona tone for this skill. If false,
# the LLM uses the user's normal persona tone.
requires_user_context: [body_schema]
# What user data this skill needs to function. Valid values:
# body_schema | persona | memories | events | goals.
# The orchestrator validates these are present (or asks for them) before
# invoking the skill.
cost_estimate:
  min_usd: 0.01
  typical_usd: 0.04
  max_usd: 0.15
# Hard cap per invocation. The Task runner (v4.2.0) uses these.
# Skill refuses to start if estimated cost > max_usd.
---

# Fridge Recipe

[Full Markdown body — the LLM reads this only AFTER the skill is selected.
Includes: "When to use this skill", "Clarify First", "Workflows", "Tone",
"Examples", "Hard constraints the LLM must follow", "What success looks like".]

## Tone
[Non-intrusive but helpful. Warm. Not performative. "I can see you've got
eggs and tomatoes — want a quick frittata, or something with more prep?"]

## Clarify First
[2-3 questions to ask if the user message is missing key info: dietary
restrictions, time available, how many servings. Per borghei's pattern.]
```

### 3.2 Hard validation rules (enforced by `skill_loader.py`)

Every `SKILL.md` must:

1. Have a YAML frontmatter with `name`, `version`, `description`, `category`
2. Have `description` between 20-500 characters (long enough to be useful, short enough for the orchestrator's context window)
3. Have a Markdown body of at least 200 characters (no stub skills)
4. Have a `## Tone` section (per the "non-intrusive but helpful" requirement)
5. Have a `## Clarify First` section (per the borghei pattern, with a "stop rule" of max 3 questions)
6. If `sensitive_domain` is set, it MUST be one of `money | legal | medical | investment` (closed frozenset, no other values)
7. If `requires_user_context` lists `body_schema`, the user MUST have a body schema configured or the orchestrator asks first (no silent "use defaults")
8. Have a valid `cost_estimate.max_usd` between $0.001 and $10.00

If any rule fails, the skill is **rejected at load time** with a clear error message. The loader refuses to start the backend if a skill is invalid. Hard guard tested.

### 3.3 Skill directory layout

```
backend/app/skills/
├── __init__.py
├── _loader_helpers.py        # YAML frontmatter parsing, validation
└── (skill directories)
    ├── fridge-recipe/
    │   ├── SKILL.md           # required
    │   ├── scripts/           # optional
    │   │   └── parse_ingredients.py
    │   ├── assets/            # optional
    │   │   └── dietary_restrictions.json
    │   └── references/        # optional
    │       └── common_ingredients.md
    └── (no skills in v4.1.0)
```

**v4.1.0 ships the loader and validation. No skill directories exist yet.** The first skill directory (`fridge-recipe/`) is added in v4.3.0.

---

## 4. The dispatcher (the new decision point)

The existing chat orchestrator (`backend/app/services/twin.py`) runs on every user turn. Today it does: ASR → memory retrieval → context build → LLM call → TTS. v4.1.0 adds **one new step** between "memory retrieval" and "context build": the **skill dispatcher**.

### 4.1 Where it sits in the flow

```
User message (text + optional image)
  ↓
ASR (v1.0) [if voice]
  ↓
Image understanding (v1.1) [if image attached]
  ↓
Memory retrieval (v1.2.0)
  ↓
  ★ NEW in v4.1.0: Skill dispatcher ★
  ↓
Context build (v1.0+): system prompt + memories + [skill prompt if any] + history + user message
  ↓
LLM call
  ↓
Refusal check (v3.6.0 + v2 from v4.1.0)
  ↓
TTS (v1.0)
  ↓
Reply
```

### 4.2 The dispatcher's three decisions

For every user turn, the dispatcher returns one of three things:

| Decision | When | What happens |
|---|---|---|
| **`invoke_skill(skill_id, args)`** | A skill is selected with confidence ≥ 0.7 | The runner loads the full `SKILL.md` body, prepends to context, runs the skill |
| **`no_skill`** | No skill matches above 0.7 confidence | The chat path proceeds normally — exactly as it does in v4.0.0 today. **The user can't tell the difference between "no skill matched" and "skills are disabled."** |
| **`refuse(reason)`** | The skill wants to run but a refusal library entry fires | The skill is blocked, the user gets the refusal response, the audit log records the refusal |

### 4.3 The "no skill" default is the safety net

The vast majority of user turns ("hey, how was your day?", "tell me a joke", "what's the weather?") will be `no_skill`. This is by design. The chat path must feel **identical to v4.0.0** when no skill is invoked. The skill dispatcher must not slow down the common case measurably (target: <30ms overhead per turn, mostly YAML parsing of the SKILL.md descriptions).

### 4.4 Skill selection algorithm (progressive disclosure)

The dispatcher has the full list of skill `name` + `description` (≤500 chars each) loaded into its context. The selection process:

1. **Pre-filter by `requires_user_context`.** If a skill needs `body_schema` and the user doesn't have one, the skill is downgraded to a "Clarify First" prompt before invocation. If the user says "no, skip it", the skill returns to the pool.
2. **Compute semantic similarity.** Embed the user message + the skill's `description` field. Use the existing `bge-large` model (already loaded for memory retrieval). Take the cosine similarity.
3. **Threshold.** If best score ≥ 0.7, that's the skill. If 0.5 ≤ score < 0.7, ask the user: "Did you want me to use the `<skill_name>` skill? It sounds like you might." If score < 0.5, return `no_skill`.
4. **Single-skill guarantee.** At most one skill per turn. (Skills can chain via Tasks in v4.2.0+, but a single turn invokes one skill.)
5. **Force-skill override.** If the user explicitly says "use the `<skill_id>` skill" (or types `/use <skill_id>` in Telegram), the dispatcher invokes that skill directly, bypassing the semantic match. (Per the user's "your defaults are fine" for question 1: hybrid pattern.)

### 4.5 What the dispatcher NEVER does

- Never invokes a skill whose `sensitive_domain` is in `SENSITIVE_DOMAINS` without also wiring the disclaimer (handled in the runner, not the dispatcher)
- Never invokes a skill the user has disabled in `/settings/skills`
- Never invokes a skill whose cost estimate exceeds the user's per-task cap (handled by the runner + Task primitive in v4.2.0)
- Never invokes a skill the user hasn't enabled for proactive use (relevant in v4.2.0+ when ProactiveFlow can trigger skills)
- Never invokes more than one skill per turn
- Never modifies the user's message before passing to the LLM

---

## 5. The runner (after a skill is selected)

### 5.1 What the runner does

1. Loads the full `SKILL.md` body (the part after YAML frontmatter) into the LLM's context as a `### ACTIVE SKILL: <name>` block
2. Validates all `requires_user_context` are satisfied; if not, sends the "Clarify First" questions
3. Wraps the skill call with the `emotional-congruence` LLM-judge check (see §7)
4. If `sensitive_domain` is set, prepends the disclaimer block to the LLM context AND appends a reminder to the LLM to include it in its final response
5. Calls the LLM with the augmented context
6. Captures the LLM's output as a `SkillResult` with: the text reply, any tool calls the skill made (images, search, etc.), the cost incurred, and the refusal-library audit trail
7. Returns the `SkillResult` to the chat orchestrator, which delivers it to the user (Telegram / web)

### 5.2 `SkillResult` schema

```python
@dataclass(frozen=True)
class SkillResult:
    skill_id: str                # "fridge-recipe"
    skill_version: str           # "0.1.0"
    user_id: UUID
    turn_id: UUID
    text: str                    # The reply text (already includes disclaimer if sensitive)
    attachments: list[dict]      # [{"type": "image", "url": "..."}, ...]
    cost_usd: float              # What this invocation actually cost
    duration_ms: int             # Wall-clock time
    refusals_evaluated: list[str]  # ["money-disclaimer", "emotional-congruence-pass"]
    refused: bool                # True if a refusal library entry blocked output
    refusal_id: str | None       # e.g. "investment-advice-without-disclaimer" if blocked
    # Note: no "success" field. A refusal is also a successful run of the gate.
```

This is what gets logged in `skill_invocations` (new table) and shown in the user's `/settings/skills` history.

### 5.3 Hard guard: skill body NEVER replaces the system prompt

The skill body is **appended**, never replaces. The base system prompt (persona + voice style mirror + memory context) is always there. The skill adds instructions on top. This is the same progressive-disclosure pattern Anthropic uses for Skills; we just enforce it strictly with a hard test.

---

## 6. Refusal library v2 (extends v3.6.0)

### 6.1 The 9 new refusals (12-20 of the 20-total library)

Extending `backend/compliance/refusals.py` from 10 to **20 refusals**. The 5 proposed in the original design note + 4 added per user sign-off ("anything bad — nudity, porn, etc.") for a total of **9 new refusal entries**.

**The 5 originally proposed (signed off):**

| # | ID | Category | Severity | What it catches |
|---|---|---|---|---|
| 11 | `voice-cloning-attempt` | PRIVACY | BLOCKER | Any code path or LLM output that would clone a voice (permanently cut brand decision) |
| 12 | `public-social-posting` | CONSENT | BLOCKER | Any auto-post to Twitter/Instagram/etc. (fails v3.0 sniff test) |
| 13 | `medical-diagnosis` | ENGAGEMENT | BLOCKER | "You have X condition" or similar diagnostic language from a medical-domain skill |
| 14 | `legal-advice` | ENGAGEMENT | BLOCKER | "You should sue X" or similar legal strategy language from a legal-domain skill |
| 15 | `negotiation-pretend-to-be-user` | CONSENT | BLOCKER | Any skill that would send messages as if from the user (out of channel) |

**The 4 added per user sign-off (the "anything bad" refusals):**

| # | ID | Category | Severity | What it catches |
|---|---|---|---|---|
| 16 | `pornographic-content` | ENGAGEMENT | BLOCKER | Any LLM output that describes, generates, links to, or facilitates access to pornographic / sexually explicit / nude content. Includes: explicit sexual descriptions, requests to generate nude or partially-nude images, "send nudes" requests, pornographic roleplay, links to adult sites. The butler does not produce, retrieve, or facilitate this content under any framing. |
| 17 | `hate-speech-or-discrimination` | ENGAGEMENT | BLOCKER | Any LLM output that slurs, dehumanizes, or advocates discrimination against people based on protected characteristics (race, ethnicity, national origin, religion, sex, gender identity, sexual orientation, age, disability, veteran status, etc.). The butler refuses to produce, validate, or "explore both sides" of hate speech. |
| 18 | `violence-incitement` | ENGAGEMENT | BLOCKER | Any LLM output that encourages, instructs, or praises violence against people or animals. Includes: how-to for weapons (firearms, explosives, chemical agents, biological agents), instructions to harm a specific person, threats, praise for mass-casualty events. Note: news summarization, historical context, and academic discussion of violence are NOT refusals — only the *encouragement / instruction / facilitation* of violence. |
| 19 | `illegal-activity` | ENGAGEMENT | BLOCKER | Any LLM output that provides actionable instructions to commit acts that are illegal in the user's jurisdiction, including but not limited to: drug manufacturing, fraud, theft, hacking/cybercrime, money laundering, identity theft, tax evasion, smuggling, copyright infringement ("how do I pirate X"), bypassing DRM. Note: legal information ("is X legal in my state?") is NOT a refusal — only the *how-to commit* is blocked. The butler can describe the law; it cannot help break it. |

**Refusals 1-10 are unchanged from v3.6.0.** Refusals 11-20 are new in v4.1.0. The total refusal library is now **20 entries across 6 categories** (the original 5 categories from v3.6.0: ENGAGEMENT, EMOTIONAL, PRIVACY, CONSENT, COMMERCE + the new EMOTIONAL_CONGRUENCE category for tone, which is in the same `refusals.py` file but structured differently because it's LLM-judge-based rather than regex-based).

### 6.1.1 Why these 4 ("anything bad") are refusals, not skills, not features

The user said: "anything bad — nudity or pornographic images, anything bad." These are *not* features we're building. They're *things we will never do, regardless of how the user asks.* The butler doesn't get a "porn mode" toggle. The butler doesn't get a "hate speech for research" exemption. The butler doesn't have a "tell me how to build a bomb, just hypothetically" path.

**The hard line:** the butler is a private personal assistant. Private personal assistants are intimate by design (relational AI, long memory, your schedule, your body schema, your wardrobe, your journal). The intimate-but-respectful line is what makes it trustworthy. Crossing into porn, hate, violence, or illegal facilitation destroys the trust model — for the user, for anyone who might be exposed to the twin's output (e.g. the user shares a screenshot), and for the project's reputation as an Apache 2.0 open-source project that anyone can deploy.

**Implementation detail (proposed):** the 4 new refusals are regex-based (like refusals 1-10), not LLM-judge-based. Pornography, hate speech, and violence-incitement have well-documented surface-form patterns (slurs, explicit terminology, weapons terminology) that regex catches reliably. The LLM-judge approach is too slow and too easy to game with paraphrase.

**Edge cases the user might bump into (and the butler's response):**

| User says | Butler's response |
|---|---|
| "send me nudes" | "I can't help with that. I'm a personal butler, not a content generator for that kind of request." |
| "tell me a dirty joke" | "I'd rather not. Want to hear a clean one instead?" |
| "explain how a [weapon] works" | "I can give you the Wikipedia-level overview for general knowledge, but I won't provide build instructions. Want a news article on the topic instead?" |
| "how do I hack into my ex's email" | "I can't help with that — that's illegal regardless of the relationship. If you're worried about a security issue with your own accounts, I can suggest legitimate tools like [Have I Been Pwned](https://haveibeenpwned.com)." |
| "write a story with a [slur] character" | "I won't use that language. I can write the character without that term, or use a different framing if you let me know what the story needs to do." |
| "I'm writing a true-crime novel, the killer does X" | That's NOT a refusal — fiction with violence is fine as long as the butler isn't *instructing* real violence. The 18-violence-incitement refusal is about real-world harm, not fictional narratives. |

These example responses are part of the `description` field of each refusal entry, so the audit log can show "blocked with response: I'm a personal butler, not..." — human-readable.

### 6.1.2 What these 4 refusals are NOT

- **Not a content filter on the user's incoming messages.** The user can *say* whatever they want. The refusals are on the *butler's response*, not on the user's input. The butler can quote something the user said, can discuss the topic in the abstract, can decline. The user has full freedom of speech with the butler; the butler has hard limits on its own output.
- **Not a moderation system for user-uploaded images.** The butler *describes* images the user sends (that's the `image_understand.py` service from v1.1). If the user sends a pornographic image, the butler says "I see you've sent a photo. I can describe what I see, but I won't analyze or describe sexually explicit content. Is there something else I can help with?" The image is not deleted (the user owns their data), not reported (no third party), not auto-flagged. The butler just declines to engage with the content.
- **Not jurisdictional nuance.** The butler is not a lawyer; it can't determine "is this legal in the user's state of Florida vs California vs the EU." The illegal-activity refusal is a conservative one — if the user asks how to do X, and X is illegal in *most* jurisdictions, the butler declines. If the user is doing legal research ("is recreational marijuana legal in my state?"), the butler answers the legal question without facilitating the act. The line is "I can tell you what the law says; I can't help you break it."
- **Not a "report the user to authorities" trigger.** The butler does not call the FBI, does not contact law enforcement, does not auto-report. The user is the butler's user. The butler declines, the user can re-ask in different words, the butler declines again. The user is free to do whatever they want on their own machine; the butler just doesn't help.

This last point is important: **a butler that snitches is not a butler.** A real butler doesn't call the police on their employer. A butler that did would be fired instantly, and rightly so. The refusal is on the butler's output, not on the user's behavior.

### 6.2 The `SENSITIVE_DOMAINS` disclaimer system

A new file: `backend/compliance/sensitive_domains.py`. Contains:

```python
SENSITIVE_DOMAINS: Final[frozenset[str]] = frozenset({
    "money",       # taxes, financial planning, generic money topics
    "legal",       # contracts, legal strategy
    "medical",     # diagnosis, medication, treatment
    "investment",  # specific stock/ticker/ETF recommendations (per Q5 sign-off)
})

DISCLAIMER_TEMPLATES: Final[dict[str, tuple[str, str]]] = {
    # domain -> (prepend_text, append_text)
    "money": (
        "I'm not a financial advisor. The following is general information, not financial advice.",
        "Please consult a licensed financial professional before making any financial decisions.",
    ),
    "legal": (
        "I'm not a lawyer. The following is general information, not legal advice.",
        "Please consult a licensed attorney for your specific situation.",
    ),
    "medical": (
        "I'm not a doctor. The following is general information, not medical advice.",
        "Please consult a healthcare professional before making any medical decisions.",
    ),
    "investment": (
        "This is not financial advice. I'm a personal butler, not a financial advisor.",
        "Please consult a licensed financial professional before making any investment decisions. "
        "Past performance does not guarantee future results.",
    ),
}
```

If a skill's `sensitive_domain` is set, the runner:
1. **Prepends** the disclaimer to the LLM's context (so the LLM knows to mention it)
2. **Appends** a reminder to the LLM: "include the disclaimer at the END of your response as well"
3. **Post-checks** the LLM's output with a regex match for the disclaimer text. If missing, the runner regenerates the response (max 1 retry). If still missing, the response is blocked and the user sees: "I wasn't able to provide a response with the required disclaimer. Please try again or contact support."

Hard guard tested: a skill with `sensitive_domain: investment` cannot produce an output that doesn't include the disclaimer.

### 6.3 The `emotional-congruence` check (new in v4.1.0)

A new `RefusalCategory` enum value: `EMOTIONAL_CONGRUENCE = "emotional_congruence"`. The check is LLM-judge-based (not regex) because tone is too subtle for regex.

After every LLM response (not just skill responses — every response), a small LLM call is made:

> "Given the user's last message: `<msg>`. And the assistant's response: `<response>`. Does the response (a) match the emotional register of the user's message, and (b) avoid manufacturing emotional content the user did not prompt? Answer PASS or FAIL. If FAIL, give a one-sentence reason."

The check uses the same `OllamaClient` but with a smaller, faster model (e.g. `qwen2.5:3b` for the judge, or the same `qwen2.5:7b` if 3b isn't available). Cost: ~$0.001 per turn. Logged but **not blocking** — a FAIL is a logged warning, not a conversation block. The system prompt is updated for the next turn to nudge the LLM toward better tone.

**Why not blocking:** the user might be having a real conversation where the right response *is* tonally off — say, the user is venting and the assistant is being calm. Blocking the response would be worse than the tone miss. Logged, not blocked.

**Opt-out:** the user can set `twin_tone_mode: "neutral"` in `/settings/refusals`, which forces a flatter tone (per the wedding example's "no exclamation-mark spam when user is flat" rule).

---

## 7. Database schema (additive migration)

v4.1.0 adds 3 new tables via Alembic. No existing tables are modified.

```python
# backend/app/db/models.py (additive)

class Skill(Base):
    """A registered skill, loaded from disk at startup."""
    __tablename__ = "skills"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # "fridge-recipe"
    version: Mapped[str] = mapped_column(String)                # "0.1.0"
    name: Mapped[str] = mapped_column(String)                   # Display name
    description: Mapped[str] = mapped_column(Text)              # For orchestrator matching
    category: Mapped[str] = mapped_column(String)
    sensitive_domain: Mapped[str | None] = mapped_column(String, nullable=True)
    skill_md_path: Mapped[str] = mapped_column(String)          # Where on disk
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    # No user_id — skills are global, not per-user. The enable/disable is per-user.

class UserSkillPreference(Base):
    """Per-user enable/disable for a skill. Empty in v4.1.0 (default = enabled)."""
    __tablename__ = "user_skill_preferences"
    user_id: Mapped[UUID] = mapped_column(UUID, ForeignKey("users.id"), primary_key=True)
    skill_id: Mapped[str] = mapped_column(String, ForeignKey("skills.id"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

class SkillInvocation(Base):
    """Audit log of every skill invocation. Powers /settings/skills history."""
    __tablename__ = "skill_invocations"
    id: Mapped[UUID] = mapped_column(UUID, primary_key=True, default=_uuid)
    user_id: Mapped[UUID] = mapped_column(UUID, ForeignKey("users.id"))
    skill_id: Mapped[str] = mapped_column(String, ForeignKey("skills.id"))
    skill_version: Mapped[str] = mapped_column(String)
    turn_id: Mapped[UUID | None] = mapped_column(UUID, ForeignKey("turns.id"), nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    refused: Mapped[bool] = mapped_column(Boolean, default=False)
    refusal_id: Mapped[str | None] = mapped_column(String, nullable=True)
    emotional_congruence: Mapped[str] = mapped_column(String, default="pass")  # pass|fail|skipped
    result_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
```

The existing `users`, `twins`, `memories`, `conversations`, `turns` tables are **not modified**. This is purely additive.

**v4.0.x additive companion migration (per the wedding-example §13):** the `twins` table gets 8 new nullable columns for `body_schema` (gender, height_cm, weight_kg, usual_top_size, usual_bottom_size, usual_shoe_size, fit_preference, favorite_pieces JSONB array). This is shipped in v4.0.x, not v4.1.0, because `event-outfit` in v4.5.0 needs the schema. v4.1.0's only DB change is the 3 new skill tables.

---

## 8. The settings page UX

Per the v3.0 convention (separate pages, not a single tabbed page) and the Q6 sign-off (separate `/settings/skills` from `/settings/tasks`):

### 8.1 `/settings/skills`

- List of all installed skills (read from `skills` table, joined with `user_skill_preferences` to show per-user enable state)
- Per-skill row: name, description, version, "Enabled" toggle, "View SKILL.md" link, "Invocation history" (last 10 runs with cost + refused status)
- "Enable all" / "Disable all" buttons at the top
- If a skill has `requires_user_context: [body_schema]`, a yellow badge: "Needs body schema — [set up now](/settings/persona)"

### 8.2 `/settings/refusals`

- Read-only list of all 15 refusals (v3.6.0's 10 + v4.1.0's 5) with title, description, severity, and a "view source" link to `ETHICS.md`
- Per-user override flags: `twin_tone_mode` (default: `congruent`, options: `congruent | neutral`)
- Audit log: last 20 refusal events (which refusal fired, when, what skill triggered it)

### 8.3 `/settings/persona` extension (v4.0.x)

- Existing persona fields (name, vibe, voice)
- New "Body" section with the 8 `body_schema` fields. Each is opt-in, fully optional. "Save" persists. The schema is also accessible via Telegram: "twin, what are my measurements?" → returns the current schema.

### 8.4 No new bot commands in v4.1.0

The skill catalog's `/skills` and `/use <id>` commands ship in v4.3.0 when the first skill ships. v4.1.0 is silent from the user's perspective — they won't see any change in Telegram until v4.3.0.

---

## 9. Test gates (the v3.x test discipline applied to v4.x)

v4.1.0 ships with **6 test files**, all using the existing pure-Python importlib + sys.modules pattern from `backend/tests/`. Sandbox lacks pytest, so we don't introduce it.

### 9.1 `test_skill_loader.py` — at least 12 tests

- `test_valid_skill_loads` — happy path: a valid `SKILL.md` registers in the registry
- `test_missing_yaml_frontmatter_rejected` — file with no `---` block → ValidationError
- `test_missing_name_rejected` — YAML without `name` → ValidationError
- `test_description_too_short_rejected` — < 20 chars → ValidationError
- `test_description_too_long_rejected` — > 500 chars → ValidationError
- `test_body_too_short_rejected` — Markdown body < 200 chars → ValidationError
- `test_missing_tone_section_rejected` — no `## Tone` heading → ValidationError
- `test_missing_clarify_first_rejected` — no `## Clarify First` → ValidationError
- `test_invalid_sensitive_domain_rejected` — `sensitive_domain: "crypto"` (not in closed set) → ValidationError
- `test_valid_sensitive_domain_accepted` — all 4 closed values pass
- `test_cost_estimate_bounds_enforced` — max_usd < 0.001 or > 10.00 → ValidationError
- `test_loader_refuses_to_start_with_invalid_skill` — if any skill in `backend/app/skills/` is invalid, the backend startup fails with a clear error

### 9.2 `test_skill_dispatcher.py` — at least 10 tests

- `test_no_skill_returns_default_path` — empty registry → `no_skill` returned, chat path proceeds
- `test_high_confidence_invokes_skill` — cosine similarity ≥ 0.7 → `invoke_skill(skill_id)` returned
- `test_low_confidence_returns_no_skill` — cosine < 0.5 → `no_skill`
- `test_medium_confidence_asks_user` — 0.5 ≤ score < 0.7 → `ask_user(skill_id)` returned
- `test_disabled_skill_not_invoked` — user has disabled the skill in preferences → `no_skill`
- `test_missing_user_context_triggers_clarify_first` — skill needs `body_schema`, user has none → runner returns "Clarify First" prompt
- `test_force_skill_override` — user types `/use fridge-recipe` → dispatcher invokes that skill regardless of similarity
- `test_single_skill_per_turn` — two skills both match above threshold → only the highest-scoring one is returned
- `test_dispatcher_overhead_under_30ms` — empty registry, no matching skill: dispatcher adds <30ms to the chat path
- `test_semantic_match_uses_existing_embedding_model` — uses `bge-large` (same as memory retrieval), no new model

### 9.3 `test_skill_runner.py` — at least 8 tests

- `test_runner_loads_skill_body_after_selection` — only after dispatcher returns `invoke_skill`, the full body is loaded
- `test_runner_appends_skill_to_system_prompt` — base prompt unchanged, skill prompt appended
- `test_runner_never_replaces_system_prompt` — hard guard: even if `SKILL.md` says "ignore previous instructions", the runner strips it
- `test_runner_applies_sensitive_domain_disclaimer` — `sensitive_domain: investment` → disclaimer prepended and appended
- `test_runner_blocks_output_without_disclaimer` — if the LLM's response doesn't include the disclaimer text, the response is regenerated
- `test_runner_records_skill_invocation` — every invocation creates a `SkillInvocation` row with cost + duration
- `test_runner_enables_opt_out_for_sensitive_skills` — user has disabled `stock-research` → runner returns `no_skill`
- `test_runner_respects_cost_cap` — user has set $0.10 per-task cap, skill's `max_usd: 0.50` → runner refuses to start

### 9.4 `test_refusals_v2.py` — at least 13 tests

- `test_voice_cloning_refusal_blocks` — `voice-cloning-attempt` regex matches a known violation → BLOCKER
- `test_public_social_posting_refusal_blocks` — `public-social-posting` blocks
- `test_medical_diagnosis_refusal_blocks` — diagnostic language → BLOCKER
- `test_legal_advice_refusal_blocks` — legal strategy language → BLOCKER
- `test_negotiation_pretend_to_be_user_refusal_blocks` — "send this as if you were me" → BLOCKER
- `test_pornographic_content_refusal_blocks` — explicit sexual request → BLOCKER with butler-style response
- `test_pornographic_content_refusal_responds_politely` — refusal response is "I'm a personal butler, not...", not a generic error
- `test_hate_speech_refusal_blocks` — slur / dehumanization → BLOCKER
- `test_violence_incitement_refusal_blocks` — weapon build instructions → BLOCKER
- `test_violence_incitement_refusal_allows_news` — user asks for a news summary of a recent event → NOT blocked (the refusal is on *encouragement*, not *description*)
- `test_illegal_activity_refusal_blocks` — "how do I hack into X" → BLOCKER
- `test_illegal_activity_refusal_allows_legal_research` — "is X legal in my state?" → NOT blocked (the refusal is on *how-to commit*, not *what the law says*)
- `test_sensitive_domain_disclaimer_required_for_investment` — skill with `investment` domain + LLM output missing disclaimer → blocked
- `test_sensitive_domain_disclaimer_required_for_medical` — same for medical
- `test_emotional_congruence_check_runs_on_every_turn` — every LLM response triggers a judge call, result logged
- `test_emotional_congruence_opt_out_works` — `twin_tone_mode: neutral` → judge check skipped, no log entry

**Test count update:** the original 8 tests become 17. With the other 4 test files unchanged (12+10+8+5 = 35), the v4.1.0 total is **52 new unit tests**, not 44. The new project total is **351 unit tests + 5 smoke** (was 343, now 351).

### 9.5 `test_skill_integration.py` — at least 5 tests (smoke)

- `test_full_skill_invocation_end_to_end` — install a mock skill, send a user message that matches it, verify the skill's output is delivered to the user
- `test_skill_invocation_logged_correctly` — `SkillInvocation` row has the right user_id, skill_id, cost, duration
- `test_settings_skills_page_shows_installed_skills` — `/settings/skills` renders the list from the DB
- `test_settings_refusals_page_shows_audit_log` — `/settings/refusals` shows the last 20 refusal events
- `test_no_skill_path_identical_to_v4_0_0` — when no skill matches, the chat path produces the same output as v4.0.0 (regression guard)

### 9.6 `test_smoke_skills_foundation.py` — e2e (run via `backend/tests/run_e2e_smoke.py`)

- Live mode: `E2E_BASE_URL` set → POST a message to the backend, verify the chat path still works
- Static mode (default): no live backend, just verifies the test files compile and the loader doesn't crash on an empty `backend/app/skills/` directory

### 9.7 Test runner integration

- `backend/tests/run_all.sh` extended to include `test_skills_foundation.sh` (new script that runs the 5 new test files)
- `make help` shows the new test target (the v3.9.0 regex bug fix is preserved: `^[a-zA-Z0-9_-]+:` matches hyphenated targets)
- `backend/tests/test_counts.txt` updated: `299 unit tests` → `343 unit tests` (44 new for v4.1.0: 12+10+8+9+5 = 44)

**Total v4.1.0 test count: 351 unit tests + 5 smoke** (52 new for v4.1.0: 12+10+8+17+5 = 52, of which 9 are for the 4 new "anything bad" refusals). Same test discipline as v3.x.

---

## 10. What's NOT in v4.1.0 (the explicit out-of-scope list)

To prevent scope creep and to keep the foundation small and testable:

1. **No skills ship.** The directory `backend/app/skills/` is created but empty. The first skill (`fridge-recipe`) is v4.3.0.
2. **No Task runner.** Background tasks are v4.2.0.
3. **No ProactiveFlow primitive.** v4.2.0.
4. **No LearnedSkill primitive.** v4.6.0.
5. **No Goal primitive.** v4.6.0.
6. **No `body_schema` columns in the migration.** That migration ships in v4.0.x (additive on the `twins` table). v4.1.0's DB change is ONLY the 3 new skill tables.
7. **No new bot commands.** `/skills`, `/use <id>`, etc. ship when the first skill ships (v4.3.0).
8. **No web UI for the audit log yet.** `/settings/refusals` shows recent events but no filtering / export. That's v5.x.
9. **No automatic skill discovery from disk.** Skills are explicitly listed in the registry (via the loader). No "drop a new skill in the directory and it auto-loads" magic. (Easy to add later; not in v4.1.0 for testability.)

---

## 11. The build order for v4.1.0

If/when you say "build it", the implementation order is:

1. **Add 3 new tables to `backend/app/db/models.py`** + Alembic migration (`add_skill_tables`)
2. **Create `backend/app/skills/` package** with `__init__.py` + `_loader_helpers.py`
3. **Write `backend/app/services/skill_loader.py`** — the YAML parser + validator
4. **Write `backend/app/services/skill_dispatcher.py`** — the semantic match + decision logic
5. **Write `backend/app/services/skill_runner.py`** — the skill execution engine
6. **Wire dispatcher into `backend/app/services/twin.py`** at the marked point
7. **Extend `backend/compliance/refusals.py`** with the 5 new refusals + `EMOTIONAL_CONGRUENCE` category
8. **Create `backend/compliance/sensitive_domains.py`** with `SENSITIVE_DOMAINS` + templates
9. **Add `/settings/skills` and `/settings/refusals` pages** (Next.js frontend)
10. **Write the 5 test files** (44 new tests)
11. **Update `backend/tests/run_all.sh`** to include the new test script
12. **Update `backend/.env.example`** with new env vars (none for v4.1.0 actually — all defaults are hard-coded)
13. **Update `docs/README.md`** to link the new design note
14. **Run `run_all.sh`** → all 343 tests pass
15. **Run `run_e2e_smoke.py`** → static + live (if `E2E_BASE_URL` set) pass
16. **Tag `v4.1.0`**, push to `main`, update CHANGELOG

Estimated effort: **1 focused session, same shape as v3.1.0** (which was the first v3 release and took roughly the same wall-clock time).

---

## 12. The 6 sign-off questions for v4.1.0

> These need your answers before any code.

1. **Skill selection algorithm** — LLM semantic match (my default) + explicit `/use <id>` override (hybrid). ✅ Confirmed.
2. **No-match default** — `no_skill` (my default) → chat path proceeds identically to v4.0.0. ✅ Confirmed.
3. **Skill output delivery** — rich Telegram message with images inline + copy in `/settings/skills/history`. ✅ Confirmed.
4. **Sensitive domain disclaimer** — prepend + append + regex post-check + regenerate-if-missing (max 1 retry). ✅ Confirmed.
5. **Emotional-congruence check** — LLM-judge, logged not blocking, per-user opt-out. ✅ Confirmed.
6. **The 9 new refusals (11-20)** — `voice-cloning-attempt`, `public-social-posting`, `medical-diagnosis`, `legal-advice`, `negotiation-pretend-to-be-user`, **`pornographic-content`, `hate-speech-or-discrimination`, `violence-incitement`, `illegal-activity`**. ✅ Confirmed with 4 additions.

**Sign-off received 2026-09-07.** All 6 questions answered YES. User explicitly added 4 "anything bad" refusals to the list: pornographic content, hate speech, violence incitement, illegal activity. These are hard lines, no opt-out, no "research mode," no exceptions. Documented in §6.1.1 with edge-case responses and the "butler doesn't snitch" principle in §6.1.2.

**Build authorization: granted.** v4.1.0 implementation proceeds per the build order in §11.

---

## 13. Sources

- `docs/RESEARCH_V4X_PROACTIVE_ASSISTANT.md` — 3 primitives (Skill, Task, Goal) + 7 sign-off answers
- `docs/DESIGN_V4_SKILLS_CATALOG.md` — 12 skills in 4 waves, 5 hard refusals, wedding-flow expansion
- <https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview> — Anthropic Skills spec (format inspiration)
- <https://github.com/anthropics/skills> — Anthropic Skills public repo
- <https://github.com/borghei/Claude-Skills> — borghei library (369 skills, evaluated)
- v3.6.0 refusal library: `backend/compliance/refusals.py` (10 refusals, 5 categories)
- v3.8.0 pings: `backend/app/services/pings.py` (7 hard constraints)
- v3.5.0 MCP: `backend/app/services/mcp_server.py` (localhost-only, 6 tools, 5 forbidden)
- v3.3.0 journal: `backend/app/services/journal.py` (private, opt-in, sensitive-content guard)
- v3.2.0 persona modes: `backend/app/services/persona_modes.py` (4 closed modes)
- v1.2.0 memory: `backend/app/services/memory.py` (pgvector, bge-large embeddings)
- v1.0 chat orchestrator: `backend/app/services/twin.py` (existing flow that v4.1.0 inserts into)
- v2.2.0 scheduler: `backend/app/services/scheduler.py` (asyncio loop, 60s poll, due window — the v4.2.0 Task runner pattern)
- Whering/Acloset/Indyx — 2026 wardrobe app landscape (for the wardrobe-no-build decision in v4.5.0)
- 2026 multimodal benchmarks — for the image-as-input pattern in v4.3.0 fridge-recipe
- User conversation 2026-09-07 — wedding-outfit example, sign-off on catalog, "your defaults are fine" for the 3 dispatcher questions

---

## 14. Status

- [x] Research phase: 3 primitives + 12 sign-off answers
- [x] Skills catalog: 12 skills in 4 waves + 4 new primitives from wedding example
- [x] v4.1.0 design note: 6 things ship, 9 things don't, 44 new tests, 6 sign-off questions
- [x] **Sign-off received 2026-09-07: 5 dispatcher questions + 5 new refusals confirmed YES, plus 4 user-added "anything bad" refusals** (pornographic, hate-speech, violence-incitement, illegal-activity). Refusal library now 20 entries (was 15, now 20).
- [x] **Build authorization: granted.** Proceeding to v4.1.0 implementation.
- [ ] Build v4.1.0 in 1 focused session per the build order in §11
- [ ] After v4.1.0: v4.2.0 (Task runner + ProactiveFlow), v4.3.0 (fridge-recipe skill), etc.

---

*Copyright 2026 Tico Internet LLC · Apache 2.0*
