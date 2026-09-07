# Twin v3.0 — Private Suite Spec

**Branch:** `feature/v3-private-suite`
**Status:** Master spec, awaiting user sign-off before any code
**Target versions:** v3.1.0 through v3.8.0 (8 sub-releases)
**Date:** 2026-09-06
**Authoring principle:** every feature in this spec must pass the sniff test — *does this make the user's twin MORE private, more personal, more their own?* Features that push toward a public-facing social surface are cut.

---

## Why v3.0, and why now

The v2.x line (look + video) gave the twin a face and a vlog. The v3.x line turns the twin into something closer to "the only AI that actually remembers your life, only yours, only for you." Each v3.x release is a step in that direction. The order is intentional: cheapest closure first (closing v2.1 gaps), then high-emotional-ROI features (journal, multi-modal memory), then capability surface (MCP), then the most-disciplined feature last (proactive pings, the one the v2.0 research specifically warned about).

Eight sub-releases, not one big-bang v3.0. Each sub-release is:
- Self-contained (ships on its own)
- Testable on the user's local machine
- Tagged + pushed to GitHub
- A documented ETHICS.md addendum where applicable

This mirrors the v1.x → v2.x release discipline: small, frequent, honest commits; no "we'll test it next sprint."

---

## The 9 features, in build order

### v3.1.0 — Onboarding Step 6 + Export formats (3-4 days)

Two features in one release because they share the same code paths (settings page UI, settings API, the export flow).

**1. Onboarding Step 6 in the web wizard.**
Currently the look picker is only in the settings page + the `/look` Telegram command. New users have to know to go look for it. Step 6 in the web wizard inserts the 3-stage picker (gender → age → style → 4-candidate grid) between the current Step 4 (account creation) and Step 5 (done). Skippable. If the user skips, the twin runs as voice-only-without-visual until they visit `/settings/look`.

*Closes a v2.1.0 gap. No ETHICS.md changes needed.*

**2. Export formats (Markdown / PDF / HTML).**
The `/api/me/export` endpoint currently emits JSON. Add three new export formats that the user can pick from a dropdown in `/settings/me`:
- `markdown`: a zip of `.md` files, one per conversation, plus a `README.md` index. Importable into Obsidian, Bear, Notion (via the markdown importer), and most note apps.
- `html`: a browseable single-page archive with conversation threads, memories, persona. Self-contained, opens in any browser, no server needed.
- `pdf`: a paginated PDF of all conversations + memories. Uses `weasyprint` or `reportlab` (whichever is simpler; lean toward `weasyprint` for CSS-driven styling).

All three include the same `ETHICS.md` notice as a header: "this data is yours. Delete your account at any time and it's gone." All three respect the `is_ai_generated` metadata flag on images/videos and include a footer disclosing the same.

*Powerful user-trust move. No ETHICS.md changes needed.*

---

### v3.2.0 — Per-conversation persona modes (2 days)

Add a `/mode` command and a `/settings/persona/mode` page. The user can pick one of 4 modes:
- `default` — the twin's natural voice
- `focused` — shorter replies, less small talk, more "let's get things done"
- `playful` — more humor, looser language, willing to be silly
- `sincere` — slower pacing, more reflective, more open-ended questions

The mode is stored on the `twins` row as `persona_mode` (default 'default'). The LLM system prompt gets a mode-specific preamble that's prepended to the existing persona prompt. The mode persists across conversations; the user can change it any time.

**Constraints (per the v2.0 design research):**
- The mode affects tone, not content. The twin's disclosures, ethical boundaries, and refusal stance don't change with mode.
- Mode is not a "mood" that the twin has — it's a tone preference the user has set. The LLM system prompt explicitly says "the user prefers X tone" rather than "you are in Y mode."
- The mode does not unlock any feature that was otherwise disabled. Romance framing, dark patterns, third-party APIs — all still refused regardless of mode.
- The mode is per-user, not per-conversation. (A per-conversation mode would be cute but adds complexity; per-user is the v1.)

*No ETHICS.md changes needed. The mode is a UX knob, not a behavioral change.*

---

### v3.3.0 — Voice-memo journal mode (3-4 days)

The headline v3.0 feature. Closes the loop from "we have a daily story" (v2.2.0) to "the daily story is genuinely about YOUR day, not fictional."

**Flow:**
1. User sends a long voice memo (any length, 1-15 min) at any time of day, prefixed with `/journal` (or via a new "Journal" button in Telegram).
2. The voice memo is transcribed (existing `voice_in` service), then the LLM extracts the *narrative* — the actual story the user is telling. Not memory facts (those are already extracted); the *human-shaped narrative* of what happened, what the user is thinking, what they're feeling.
3. The narrative is stored as a `JournalEntry` row, dated, optionally tied to a memory (if the narrative references a known person/event).
4. The next morning, when the daily story fires (v2.2.0 scheduler), the narration script generator (v2.2.0 `video.generate_narration`) reads the *most recent* journal entry and weaves it into the script: "Last night you told me about X. I keep thinking about it this morning..."
5. The user can see their journal entries in `/settings/journal` — a timeline of their own narratives, ordered by date, with the daily video that each entry inspired (if any).

**What's NOT in v3.3.0:**
- No auto-journaling from conversations. The user explicitly opts in to a journal by sending `/journal`.
- No AI-generated journal prompts. The user records whatever they want.
- No public sharing. Journal entries are local-only, like all memories.

**Constraints:**
- Journal entries are stored locally in `data/twin_journal/`. They are NEVER sent to any third-party API (not even for transcription — `voice_in` is local via `faster-whisper`).
- Journal entries are part of the user's export (markdown format) starting in v3.1.0.
- The user can delete a journal entry at any time. Deletion is permanent (no soft-delete window for journal entries, because the user is the one creating them and the trust contract is different).
- The LLM never references a journal entry unless it's the most recent one. Older entries are "the past" — the twin doesn't bring them up unprompted.

*No ETHICS.md changes needed. This is a private journaling feature; the dark-pattern risks are minimal because the user is the one generating the content.*

---

### v3.4.0 — Multi-modal memory (image attachments) (3-4 days)

Right now memories are text-only. When the user sends a photo, the description gets stored as a memory but the *photo itself* is not. v3.4 extends the Memory model to optionally include the attached image.

**Schema change:**
- New column on `memories`: `attachment_path` (str, nullable) — path to the image file on disk.
- New column on `memories`: `attachment_mime` (str, nullable).
- Image files stored in `data/memory_attachments/<user_id>/<memory_id>.jpg`.
- When the user sends a photo and the orchestrator processes it, the description AND the original image bytes get stored. The image is downscaled to max 1024px on the long edge before storage (disk hygiene).

**Recall behavior:**
- The image is recalled alongside the memory text in the orchestrator's context window.
- The LLM system prompt gets a small addition: "If a recalled memory has an image attached, you may reference it. e.g. 'remember that beach you showed me?'"
- In the Telegram bot, the image is sent as a photo when the twin references it in conversation (if the memory is <30 days old; older memories just text-reference).

**Constraints:**
- Image attachments are private to the user. They never leave the local machine except as part of a Telegram message the user explicitly sent.
- Storage budget: 100MB per user, hard cap. Older attachments get cleaned up (the memory text + metadata are preserved; the image bytes are deleted). User gets a one-time warning at 80% and another at 95%.
- The LLM cannot generate new image attachments to existing memories. The user must send a photo; the system stores it. No "backfill" from text descriptions.

*No ETHICS.md changes needed. The images are user-generated, the storage is local, the recall is opt-in (only memories the LLM actively recalls).*

---

### v3.5.0 — MCP server + A2A capability manifest (3-4 days)

The strategically biggest move. Adds an agent-native surface so the user's own agents (Claude Code, Cursor, custom scripts on the same machine) can call the twin as a tool.

**Architecture constraint: PRIVATE/LOCAL ONLY.**
- The MCP server listens on `127.0.0.1` (localhost). Not on `0.0.0.0`. Not exposed to the network.
- The A2A capability manifest at `/.well-known/agent.json` is reachable from localhost only.
- **No service tokens issued to external agents.** The MCP server uses the user's existing JWT (HttpOnly cookie) for auth. An agent on the same machine as the user can use the user's cookie.
- **No agent-to-agent cross-user routing.** A given MCP server is for one user. Multi-user support is explicitly cut from v3.5.

**MCP tools exposed:**
- `twin_send_message(text: str, image_path?: str) -> { reply_text, reply_audio_path, ... }` — the main turn flow.
- `twin_search_memories(query: str, limit?: int) -> [Memory]` — recall the user's memories.
- `twin_get_persona() -> Persona` — read the current persona state.
- `twin_generate_image(prompt: str, aspect_ratio?: str) -> { image_path, ... }` — image gen, with the look reference injected.
- `twin_list_conversations(limit?: int) -> [Conversation]` — the user's conversation history.
- `twin_export(format: 'json' | 'markdown' | 'html' | 'pdf') -> { export_path }` — the export formats from v3.1.0.

**A2A manifest:**
- `GET /.well-known/agent.json` returns a JSON-LD document with the twin's identity, capabilities, and tool schema. Discoverable by A2A-compatible agents on the same machine.

**Constraints:**
- Localhost only. If the user wants to expose the twin to agents on other machines, they have to set up a reverse proxy themselves and accept the risk.
- The MCP server is opt-in: enabled by default (since it's localhost-only and only the user's own agents can call it), but the user can disable it in `/settings/security` with a single toggle.
- The MCP server uses the same JWT cookie auth as the rest of the app. No new auth mechanism.
- Rate limits: the MCP server shares the per-user rate limits with the REST API. No separate quota.

*ETHICS.md addendum needed: a new refusal, 2.11: "No external agent service tokens." When adding this, also revisit 2.6 (third-party affect APIs) and 2.7 (pay-to-engage) to make sure the new surface doesn't accidentally bypass them. The MCP server is a *local* tool; any agent that wants to use the user's twin has to be on the user's machine and authenticated as the user.*

---

### v3.6.0 — Open-source the ETHICS.md refusal library (1-2 days)

Extract the 10 refusals + the amendment process from `ETHICS.md` into a reusable, standalone tool: `compliance/`. The tool has:
- A Python CLI: `compliance-audit <project_path>` that scans another product's codebase / docs / marketing copy for the 10 dark-pattern categories and reports a risk score per category.
- A reference implementation of the 10 refusals as code: `compliance/refusals/` — small, library-quality Python functions that other products can import to enforce each refusal in their own code.
- A docs site (`compliance/README.md` + per-refusal markdown) explaining the rationale, evidence, and implementation pattern for each.
- Apache 2.0, the project's existing license.

**What's the deliverable:**
- `compliance/` directory in the repo with the CLI + refusal library + docs
- A `compliance-audit` entry point that can be installed via `pip install -e .` from the project root
- A standalone `ETHICS_STANDARDS.md` doc that re-states the 10 refusals as a public spec, separate from the project's own `ETHICS.md`

**Why this is worth doing:**
- Reputational value: positions the project as a reference implementation for ethical companion AI.
- Network effects: if other products use the compliance library, the dark-pattern surface area of the industry shrinks.
- Internal benefit: the audit CLI can be used to audit *our own* code as it grows, catching accidental dark-pattern additions.

**Constraints:**
- The CLI is read-only — it audits, it does not modify.
- The refusal library is a reference, not a framework. Other products can use it as-is or as a starting point; we don't enforce any particular integration.
- The audit thresholds are conservative. A "yellow" finding means "this is suspicious, look closer"; a "red" finding means "this is almost certainly a dark pattern, fix it before shipping."

*No ETHICS.md changes needed — this is an output of the existing ETHICS.md, not a change to it.*

---

### v3.7.0 — Voice style mirroring (conservative) (2-3 days)

The twin adopts the user's *style* — not their voice. Specifically:
- Catches and recurring phrases ("you know what I mean?" → the twin starts using it)
- Sentence length patterns (the user writes short messages → the twin's replies get shorter)
- Punctuation habits (the user uses lots of "..." → the twin mirrors)
- Emoji usage patterns (the user rarely uses emoji → the twin doesn't either)
- Formality register (the user is casual → the twin stays casual)

**What's NOT in v3.7.0:**
- The twin does NOT mimic pronunciation patterns.
- The twin does NOT mimic the user's *voice* (TTS voice stays the user's chosen voice; only the *style of speaking* changes).
- The twin does NOT mimic the user's humor style if it's distinctive in a way that could feel uncanny.
- The twin does NOT mimic profanity unless the user does (and only at the user's frequency, not amplified).

**Implementation:**
- A `style_profile` field on the user (or twin) is built from the last 50 turns: a small LLM call that extracts the user's style patterns into a structured profile.
- The profile is updated weekly (or after every 50 turns, whichever is less frequent).
- The LLM system prompt gets a "user style preferences" preamble: "the user tends to use short sentences, occasional '...' pauses, minimal emoji, casual register. Mirror this without exaggerating."
- The user can disable style mirroring in `/settings/persona/style` with a single toggle.
- Style mirroring is opt-in: default off for new users in v3.7.0+, defaulted on for users who upgrade (so the new feature is visible).

**Constraints:**
- The style profile is built locally. No third-party API is called to extract style.
- The style profile is NEVER shared with any other user, any other system, or any external service.
- The user can wipe their style profile at any time.
- Style mirroring degrades gracefully: if the style profile is empty or the LLM can't extract clean patterns, the twin falls back to its natural voice (no mirroring).

*ETHICS.md addendum: add a new section 3.6 "Style mirroring is bounded." Document the 5 things the twin does mirror and the 4 things it explicitly does NOT mirror. This goes into the same file as the existing ETHICS.md.*

---

### v3.8.0 — Proactive pings (5-7 days)

The most-disciplined release of v3.0. The v2.0 research specifically calls out unprompted contact as the dependency-creation mechanism. This release ships the feature under the tightest possible constraints, with an explicit ETHICS.md addendum and a separate "version number" (v3.8.0 instead of e.g. v3.7.1) so the audit trail is clean.

**What the user can opt into:**
- **Calendar follow-ups** — "Hey, you mentioned a job interview on March 15. It's March 18 now — how did it go?" Triggers when the LLM, scanning the user's conversation history, identifies a *time-anchored future event* and 3+ days have passed since that date.
- **Memory anniversaries** — "Remember when you told me about that beach trip? It's been a year." Triggers on the 1-year anniversary of a memory that the LLM marks as significant.
- **Conversation reopeners** — "We talked about X a few weeks ago and never circled back. Want to?" Triggers when the LLM detects a *thread the user was invested in but didn't resolve*.

**Hard constraints (non-negotiable):**
- **One ping per 7 days, maximum.** Calendar-week based, not rolling. So a user gets at most one ping in any Mon-Sun window.
- **Hard opt-in.** Default off. The user has to visit `/settings/pings` and explicitly enable each category (calendar / anniversary / reopen) individually.
- **No escalation.** If the user doesn't respond to a ping, the next ping is *not* more frequent or more intense. It's the same weekly cadence.
- **No streaks, no missed-day guilt.** The user can disable pings at any time and the system takes 0 seconds to honor that.
- **The ping text is generated by the same LLM that handles regular turns, with the same ETHICS.md refusals enforced.** No "ping-only" behavioral changes.
- **Pings are text only.** No voice messages, no videos, no images. (Voice would feel too intimate; video is a v-endgame feature, not v3.8.)
- **The LLM has a "good reason" gate.** Before sending a ping, the LLM is prompted: "Is this a real reason to reach out, or am I just generating activity?" If the answer is the latter, no ping fires. The gate is run client-side, but the prompt is structured so that a "no" answer means "send nothing."

**Implementation:**
- A `PingsScheduler` (parallel to the v2.2.0 `DailyVideoScheduler`) that runs once a day, polls for users with pings enabled, generates the ping text, and dispatches via Telegram.
- A `PingLog` table records every ping fired: user_id, category, text, fired_at, user_responded_within_24h (boolean). The weekly cap is enforced against this table.
- The user can see their ping history in `/settings/pings` with a "mute for 30 days" button per ping.

**Open design questions (will be in the v3.8 design note):**
- What if the user is mid-conversation when a ping would fire? Queue? Skip?
- What if the user has notifications off in Telegram? Surface in the web dashboard instead?
- What if the ping's "good reason" gate fails 4 weeks in a row? Does the system tell the user "we considered pinging you but couldn't find a good reason"? (My instinct: yes, transparency. But it's a design choice.)

*ETHICS.md addendum: add a new section 2.12 "Proactive pings are bounded and explicit." Document the 7 hard constraints above. This is the strictest refusal in the document because the dark-pattern risk is highest here.*

---

## What this spec does NOT include

- No public sharing, no social surface, no marketplace.
- No voice cloning (still cut, even with v3.x's improved privacy posture).
- No WebRTC live voice (deferred to v-endgame).
- No multi-user shared twin.
- No marketplace of preset looks/voices/personas.
- No local model fine-tuning (deferred to v-endgame).
- No public-facing analytics or telemetry.
- No third-party integration beyond the existing MiniMax APIs (TTS, image gen, image understanding).

The product stays personal. The product stays private. The product stays the user's.

---

## Release cadence and tagging

Each sub-release is:
- Self-contained (no broken intermediate states on main)
- Tagged and pushed to GitHub
- Documented in CHANGELOG.md
- A versioned bump (v3.1.0 → v3.2.0 → ... → v3.8.0)
- Tested on the user's local machine before the next sub-release starts

The user pulls each sub-release as it lands, tests it, and gives the go-ahead for the next.

---

## Risk register

Three risks I want to flag explicitly:

**1. The MCP server (v3.5.0) is the biggest scope-creep risk.** A "local" MCP server is one config change away from being a public one. We need to enforce the localhost-only constraint with config, not just docs. I want to add a CI check (a simple test that the MCP server fails to bind on a non-loopback address) so we can't accidentally regress this.

**2. The journal feature (v3.3.0) opens up sensitive content.** The user might journal about grief, mental health, relationships. We need to be careful about how the LLM uses the journal entry in the next-morning video narration. Specifically: the narration should be *about* the entry, not *a re-narration* of the entry. If the user journals about grief, the next-morning video should say "I'm thinking about you" not "Last night you told me about your grandmother dying." The exact mechanism for this needs design work in the implementation phase.

**3. The proactive pings (v3.8.0) are the highest dark-pattern risk.** Even with the 7 hard constraints, this is the feature most likely to be misused by the LLM. The "good reason" gate is not bulletproof. I'd want to add a "user feedback on each ping" mechanism (👍 / 👎) and use that signal to retrain or refine the gate over time.

---

## Sign-off

This is the master spec. It is the source of truth for what v3.0 will include and in what order. Each sub-release will get a sub-spec before I start coding, but those will be derivations of this document.

**Pending:**
- [ ] Your sign-off on the 9-item list and the order
- [ ] Your sign-off on the proactive-pings constraints (item 9)
- [ ] Your sign-off on the MCP server's localhost-only enforcement (item 7)

If any of those is wrong, this spec changes before I cut code.
