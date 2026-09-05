# Digital Twin — MVP Spec

**Goal:** One user, one device, gets real value from talking to their twin every day. Ship before anything else.

**Version target:** v1.0.0 (stable, end-of-MVP release)

**Cutoff date:** None — when the spec is done, MVP is done. No new features in v1.0.

---

## 1. What's already done (v0.5.9)

This is the floor. Everything below is built and works:

- **Backend** — FastAPI + async SQLAlchemy + Postgres/pgvector + Redis
- **LLM** — Ollama with Qwen 2.5 7B + bge-large embeddings
- **TTS** — MiniMax T2A v2 (HTTP, direct) with 12 curated voices + F0 matching
- **STT** — faster-whisper large-v3 on CPU
- **Auth** — email + password, JWT in HttpOnly cookies, 1-day access / 30-day refresh
- **Onboarding** — 5-round questionnaire, voice picker, optional Telegram link, account creation
- **Settings** — profile, persona (with editable pills), voice, memories, conversations
- **Telegram bot** — voice/text in, voice reply out
- **Help page** — step-by-step Telegram setup for non-technical users

---

## 2. What an MVP actually requires

The current build has *features*. An MVP has *working daily value*. Three things separate them:

### 2.1 Reliability — "it works every time I open it"

| Issue | Current | MVP needs |
|---|---|---|
| Backend crashes on missing imports (Request, status, useRef) | Multiple shipped, hot-patched | Zero crashes from missing imports in any happy path |
| Frontend cache issues | Browser caches old JS, user gets stale UI | Cache-busted on every deploy |
| DB migrations on schema change | Manual `init_db()` with IF NOT EXISTS | Alembic, version-tracked |
| .env.example not complete | Some envs undocumented | Full `.env.example` with comments |
| Error messages to user | "Failed to Fetch" | Human-readable error with next-step hint |
| Onboarding first-run | Sometimes bot isn't ready, user blocked | "Bot not responding? Skip for now, link later" |
| Settings save failures | Silent fail | Toast notification "Saved" / "Couldn't save, retry" |

### 2.2 Polish — "I want to use this every day"

| Item | MVP needs |
|---|---|
| Empty states | Every page has a "what this is" message when empty |
| Loading states | Spinner or skeleton on every async action |
| Mobile responsive | Works on phone (this is a voice-first product!) |
| Onboarding analytics | "30% done", "2 min left" so user knows how long |
| Settings landing page | `/settings` redirects to `/settings/profile`, with overview cards |
| Voice sample on first-time voice picker | "Try it: 'Hello, this is your twin speaking'" |
| Persona summary on /settings/persona | Character count, "Edit" button is clear |

### 2.3 Trust — "I trust this thing"

| Item | MVP needs |
|---|---|
| Open source license file | Apache 2.0 LICENSE in repo root |
| Privacy policy | One page, plain English, linked from signup |
| Data export | `GET /api/me/export` → JSON download of all user data |
| Account deletion | `DELETE /api/me` → hard delete with confirmation modal |
| Status page | `/status` shows LLM/TTS/Whisper/SearXNG health (already on `/api/services/status`, just expose it) |
| Logs visible to user | `/settings/profile` shows "Last login: ..." (already there) and "Account created: ..." (already there) |

---

## 3. What is NOT in MVP (cut list)

These are tempting but not blocking. Park them for v1.1+.

- ❌ Multi-device session management (one device is fine for MVP)
- ❌ Password reset flow (CLI `set-password` is enough for solo use)
- ❌ Account export to file (we have `/api/me` already, can add later)
- ❌ Telegram linking codes (current "paste your user ID" works for 1 user)
- ❌ Paid tier / Stripe (parked to v-endgame — not even in v1.1/v1.2/v1.3)
- ❌ Voice cloning (CUT PERMANENTLY — not in MVP, not in v1.1, not in any version. Decided 2026-09-05.)
- ❌ Analytics dashboard ("your twin knows you 12 things, you've chatted 47 times") (nice, not MVP)
- ❌ WebRTC live voice mode (you only need Telegram for voice in MVP)
- ❌ Search across memories (pgvector supports it, but UI is extra work)
- ❌ Multi-language support (English-only is fine for MVP)

---

## 4. MVP build order

Numbered in execution order. Each item ends with a test that proves it works.

### Phase 1 — Make what exists not crash (1 day)
1. **Alembic migrations** — replace `init_db()` schema creation with version-tracked migrations. Existing tables don't change; new deployments start from a known state. Test: drop a column, run migration, verify it comes back. Also adds `password_hash`, `name`, `last_login_at` to initial migration so the 009 patch goes away.
2. **Cache-bust the frontend** — bump `APP_VERSION` on every build, add `Cache-Control: no-cache` headers in dev. Test: deploy v1.0, user never sees v0.5.x in the top-left.
3. **Complete `.env.example`** — every var in `config.py` documented. Test: copy `.env.example` to `.env`, fill nothing, server starts (with warnings about what's missing, no crash).
4. **Add global error handler** — wrap API client calls so 500/400/network errors show a friendly toast instead of "Failed to Fetch". Test: kill the backend, click a button, see "Couldn't reach the server — is it running?"

### Phase 2 — Daily-use polish (1-2 days)
5. **Mobile responsive** — test every page at 375px width (iPhone SE). Fix anything that breaks. Test: open every page on phone, no horizontal scroll, all buttons thumb-reachable.
6. **Empty states everywhere** — every list page (memories, conversations) shows a friendly empty state. Test: fresh user, all pages have guidance.
7. **Loading states** — every async action has a spinner or skeleton. Test: every button click has feedback within 200ms.
8. **Onboarding progress** — show "Round 2 of 5 · 2 min left" estimate. Test: progress bar and estimate are visible throughout the questionnaire.
9. **Settings landing page** — `/settings` shows overview cards (Twin status, Account, Telegram link) instead of redirecting. Test: first click on "Settings" lands on a useful overview.
10. **Voice picker demo phrase** — "Try it: 'Hello, this is your twin speaking'" plays when user clicks the play button. Test: every voice plays a consistent sample phrase.

### Phase 3 — Trust (1 day)
11. **LICENSE file** — Apache 2.0 in repo root. Test: `git clone`, see LICENSE.
12. **Privacy page** — `/privacy` plain-English, linked from signup form. Test: legal-readable, no jargon, links to data export + delete.
13. **`GET /api/me/export`** — returns full user JSON (user, twin, conversations, turns, memories). Test: download, verify all data present.
14. **`DELETE /api/me`** — hard delete with confirmation modal. Cascades through User → Twin → Conversation → Turn → Memory. Test: delete, log in again, get "user not found".
15. **`/status` page** — public, shows service health. Test: stop Ollama, status turns red, restart, status turns green.

### Phase 4 — Smoke test (0.5 day)
16. **Run the full happy path manually** — fresh DB, fresh user, full onboarding, talk to bot for 5 minutes, check settings, change voice, forget a memory, export data, delete account. Screenshot each step.
17. **One end-to-end pytest** — `tests/test_smoke.py` that creates a user, runs onboarding, sends a message, checks response. This catches the "missing import" class of bug forever.
18. **Tag v1.0.0** in git, write CHANGELOG.md, publish final zip.

---

## 5. Definition of Done

MVP is done when ALL of these are true:

- [ ] A new user can install, run `start_dev.sh`, complete onboarding, talk to their twin, and change settings, all without any code-level debugging
- [ ] `tests/test_smoke.py` passes (full happy path)
- [ ] All 17 phases above are complete
- [ ] No `print()` statements left in production code
- [ ] No TODO / FIXME / XXX in production code
- [ ] LICENSE file present
- [ ] Privacy page live
- [ ] Can export + delete account
- [ ] Mobile responsive at 375px
- [ ] User can roll back to a previous version via `git checkout v0.5.9`
- [ ] No crashes from missing imports in any happy path
- [ ] v1.0.0 tagged in git

---

## 6. What MVP is NOT

MVP is not "the best version of this app." MVP is "the smallest version that delivers real value reliably." Once v1.0 ships:

- v1.1 — paid tiers, password reset, multi-device
- v1.2 — voice cloning, analytics dashboard
- v1.3 — web voice mode (WebRTC), memory search UI
- v2.0 — multi-user (the "SaaS" version)

Each of these is a separate decision with its own spec.

---

## 7. Open questions for the user

1. **Deployment target** — is MVP "runs on your 4070 Super" or "deploys to a VPS with one click"? Affects Docker packaging and config defaults.
2. **First-run experience for a non-technical user** — is the help page the only onboarding doc, or do we need a quickstart video / getting-started CLI?
3. **Voice for the twin** — should MVP default to a specific voice (e.g. "Calm Woman" based on user's pick), or always ask?
4. **Memory review cadence** — should the system periodically surface memories for the user to confirm/edit, or just let them accumulate?
5. **Telegram required for MVP?** — currently it's optional (you can use the web without it). Confirm that's the right call.

These are not blockers for starting Phase 1. Answering them now just prevents churn later.
