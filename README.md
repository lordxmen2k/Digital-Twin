# Digital Twin

**Status:** v4.0.0 — Private Suite (2026-09-07) — 9 sub-releases (v3.1.0 → v3.9.0) merged to main
**License:** Apache 2.0
**Copyright:** 2026 Tico Internet LLC

A voice-first, memory-equipped, **private** AI companion that
lives in Telegram and on the web. The twin learns the user's
personality through a one-time questionnaire and gets MORE like
them the more they talk. All AI runs locally on a single RTX 4070
Super (12GB VRAM); only TTS hits the MiniMax API.

The v3.x "private suite" series — every feature makes the twin
MORE private, MORE personal, MORE the user's own. NO public or
social surface. See [docs/SPEC_V3_PRIVATE_SUITE.md](docs/SPEC_V3_PRIVATE_SUITE.md)
for the full design rationale.

---

## Quick start (5 minutes)

### One-time setup
```bash
git clone <your-repo> digital-twin
cd digital-twin
bash scripts/setup_dev.sh
```

This will:
1. Start Postgres + Redis containers
2. Create the Python 3.13 venv and install backend deps
3. Copy `.env.example` → `.env`
4. Run Alembic migrations

### Edit `.env`
```bash
nano backend/.env
```

Required:
- `TELEGRAM_BOT_TOKEN` — get one from [@BotFather](https://t.me/BotFather) (free, 5 min)
- `MINIMAX_API_KEY` — get one from [platform.minimax.io](https://platform.minimax.io) (free tier covers solo use)
- `JWT_SECRET` — generate with `python -c "import secrets; print(secrets.token_urlsafe(64))"`

### One-time installs
```bash
bash scripts/setup_ollama.sh       # Pulls Qwen 2.5 7B + bge-large (~6GB)
bash scripts/setup_searxng.sh      # Starts SearXNG container
```

### Run
```bash
bash scripts/start_dev.sh
```

Open:
- **Frontend:** http://localhost:3000
- **Backend API docs:** http://localhost:8000/docs
- **Service health:** http://localhost:8000/api/services/status

### First-time use
1. Go to http://localhost:3000/onboarding
2. Answer the 5-round questionnaire (~5 min)
3. Pick a voice
4. Optionally link Telegram
5. Pick a visual look (v2.1 — face for the twin's images)
6. Create your account (email + password)
7. You're in. Talk to your twin on Telegram or on the web.

### Common dev tasks
```bash
make help        # Show all available make targets
make test        # Run all unit + smoke tests
make test-v3     # Run only the v3.x unit tests
make test-e2e    # Run the e2e smoke against a live server
make status      # Check service health
make reset       # Wipe all user data, keep schema
make compliance-audit  # Scan the codebase for ETHICS.md violations
```

---

## What's in v3.0 (private suite)

The v3.x series is the "private suite" — every feature makes the
twin MORE private, MORE personal, MORE the user's own. NO public
or social surface. See [docs/SPEC_V3_PRIVATE_SUITE.md](docs/SPEC_V3_PRIVATE_SUITE.md).

### v3.1 — Onboarding Step 6 + Export formats
- Onboarding now has a 6th step: pick the twin's visual look
- Export your data as JSON, Markdown (zip), HTML, or PDF
- ETHICS.md disclosure baked into every export

### v3.2 — Persona mode (4 modes)
- `/mode` bot command + `/settings/persona/mode` page
- 4 modes: `default`, `focused`, `playful`, `sincere`
- The mode is a *tone modifier*, not a new personality
- Explicitly NO romantic / professional / roleplay modes (tested)

### v3.3 — Voice-memo journal
- `/journal` command + `/settings/journal` page
- Private, opt-in, off by default (per ETHICS.md 2.10)
- 5-level mood tag (great / okay / meh / low / rough)
- Sensitive-content guard: grief/anxiety entries are summarized ABOUT, never re-narrated
- Optional video hook: the next-morning video can use the latest journal entry

### v3.4 — Multi-modal memory (image attachments)
- Memories can have an image attached
- 100MB per-user storage cap (hard-coded, no env override)
- Allowed: PNG, JPEG, WebP, GIF. Not SVG (XSS), not PDF
- Raw image bytes NEVER reach the LLM. Only the description does.

### v3.5 — MCP server + A2A manifest
- Model Context Protocol server on `127.0.0.1:8765`
- `.well-known/agent.json` advertises the twin's capabilities
- 6 tools: `send_message`, `search_memories`, `get_persona`, `generate_image`, `list_conversations`, `export`
- 5 hard constraints: localhost-only, no service tokens, no cross-user routing, 6-tool allowlist, honest manifest
- See [docs/DESIGN_V3_5_MCP.md](docs/DESIGN_V3_5_MCP.md)

### v3.6 — Open-source ETHICS.md refusal library
- The 10 ETHICS.md refusals as Python dataclasses
- `compliance-audit` CLI: scan any project for the 10 patterns
- Apache 2.0 — fork it, adapt it, ship it
- See [backend/compliance/README.md](backend/compliance/README.md)

### v3.7 — Voice style mirroring
- `/settings/style-mirror` — opt-in, default off
- 5 mirrored features: catches, sentence length, punctuation, emoji usage, formality
- 4 NOT mirrored: pronunciation, voice, distinctive humor, profanity amplification
- Profile updated weekly from the last 50 turns (no drift)

### v3.8 — Proactive pings
- `/settings/pings` — opt-in, default off
- 1 text ping per calendar week, max
- "Good reason" gate (only 5 reasons are allowed)
- 6 forbidden reasons (engagement / re-engagement / streak_break / etc.)
- 👍/👎 feedback with ±10%/month adaptation cap
- NO streak counter in the UI (per the spec)
- See [docs/DESIGN_V3_8_PROACTIVE_PINGS.md](docs/DESIGN_V3_8_PROACTIVE_PINGS.md)

---

## What's in v1.0.0 (the MVP)

### Features
- **Authentication**: Email + password with JWT in HttpOnly cookies (1-day access, 30-day refresh)
- **Onboarding-first flow**: 5-round questionnaire → voice picker → optional Telegram → "Save your twin" → dashboard
- **5 settings pages**: profile, persona (with editable pills), voice, memories, conversations
- **Telegram bot**: Voice and text messages in, voice replies out
- **3 trust pages**: /help (setup guide), /privacy (data policy), /status (live health)
- **Data export**: Download all your data as JSON
- **Account deletion**: Hard delete with cascade, double-confirm in UI
- **Apache 2.0 licensed**, open source

### Reliability
- **Alembic migrations**: Schema is version-tracked. `make migrate-up`
- **Friendly errors**: "Failed to Fetch" → "Couldn't reach the server. Is it running on 8000?"
- **Mobile responsive**: Works on phone at 375px
- **End-to-end smoke tests**: 50+ tests in `tests/test_smoke.py` covering the full happy path
- **299 unit tests across 10 test suites** — every hard guarantee has a test
- **No crashes from missing imports** in any documented happy path

### Architecture
- **Backend**: FastAPI + SQLAlchemy 2.0 (async) + pgvector + Redis
- **Frontend**: Next.js 14 (App Router) + React 18 + TypeScript
- **LLM**: Ollama with Qwen 2.5 7B (chat) + bge-large (embeddings)
- **STT**: faster-whisper large-v3 on CPU
- **TTS**: MiniMax T2A v2 (primary), with a fully local **Kokoro-82M** fallback
  (ONNX Runtime) so voice replies keep working with no cloud credit
- **Bot**: python-telegram-bot
- **Search**: SearXNG (optional)

---

## Repo structure

```
twin_project/
├── backend/                          # FastAPI + Telegram bot
│   ├── app/
│   │   ├── api/                      # REST endpoints
│   │   │   ├── auth.py               # Signup, login, logout, me
│   │   │   ├── me.py                 # Export, delete account
│   │   │   ├── onboarding.py         # Wizard endpoints
│   │   │   ├── settings.py           # Profile, persona, voice
│   │   │   ├── memories.py           # Memory CRUD
│   │   │   ├── conversations.py      # Conversation history
│   │   │   └── telegram_webhook.py   # Webhook receiver
│   │   ├── bot/                      # Telegram bot handlers
│   │   ├── core/                     # Config, auth deps
│   │   ├── db/                       # Models, session, migrations CLI
│   │   ├── services/                 # Business logic
│   │   │   ├── persona.py            # Persona generation
│   │   │   ├── memory.py             # pgvector memory
│   │   │   ├── voice_out.py          # MiniMax TTS
│   │   │   ├── voice_in.py           # faster-whisper
│   │   │   ├── llm.py                # Ollama client
│   │   │   ├── search.py             # SearXNG client
│   │   │   ├── twin.py               # Main orchestrator
│   │   │   └── auth.py               # JWT, password hashing
│   │   ├── cli.py                    # Admin CLI (set-password, list-users)
│   │   └── main.py                   # FastAPI entry
│   ├── migrations/                   # Alembic
│   │   └── versions/                 # Migration files
│   ├── tests/                        # pytest (smoke + unit)
│   ├── alembic.ini
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── MIGRATIONS.md                 # Alembic runbook
│   └── .env.example
├── frontend/                         # Next.js
│   ├── app/                          # App router pages
│   │   ├── onboarding/               # Wizard
│   │   ├── settings/                 # 5 settings pages
│   │   ├── login/ signup/            # Auth pages
│   │   ├── help/ privacy/ status/   # Trust pages
│   │   ├── api-client.ts             # Friendly API client
│   │   ├── auth-context.tsx          # Auth provider
│   │   └── version.ts                # APP_VERSION constant
│   ├── components/                   # Nav, HomeCta
│   └── package.json
├── scripts/                          # Shell scripts
│   ├── setup_dev.sh                  # One-time install
│   ├── start_dev.sh                  # Run dev stack
│   ├── setup_ollama.sh               # Pull Ollama models
│   ├── setup_searxng.sh              # Start SearXNG
│   └── build_zip.sh                  # Build versioned zip
├── docs/
│   ├── MVP_SPEC.md                   # MVP spec (17 phases)
│   ├── ARCHITECTURE.md               # System architecture
│   ├── DEPLOYMENT.md                 # Production deployment
│   └── MIGRATIONS.md                 # (also in backend/)
├── Makefile                          # Common dev tasks
├── LICENSE                           # Apache 2.0
├── CHANGELOG.md                      # Version history
└── README.md                         # This file
```

---

## Cost (solo use)

| Item | Monthly |
|---|---|
| Electricity (4070 Super, ~220W, 24/7) | ~$22 |
| MiniMax TTS (~30 min/day) | ~$9 |
| **Total** | **~$31/mo** |

No paid tiers in v1.0.0. No payment system. No ads. No tracking.

---

## Concurrency

- 1-5 concurrent users: snappy
- 5-10: 5-8s response time
- 10-15: 10-15s
- 20+: needs second GPU or queueing

For v1 (you + ~20 beta friends): single 4070 Super is plenty.

---

## What's NOT in v1.0.0 (cut list)

These are explicitly out of scope. See `docs/MVP_SPEC.md` for the full rationale.

- Multi-device session management (one device is fine)
- Password reset (use `make cli` or the CLI script)
- WebRTC live voice (Telegram is fine for v1)
- Voice cloning (cut permanently, not in any version)
- Paid tiers / Stripe (parked to v-endgame)
- Analytics dashboard
- Web search UI for memories
- Multi-language (English only)

---

## Upgrading

Within the 1.x line, all upgrades are backwards-compatible. To upgrade:

```bash
cd /path/to/twin_project
git pull
make migrate-up
make run
```

To roll back:
```bash
git checkout v0.5.9    # or any previous tag
make migrate-up
```

---

## License

Apache 2.0. See `LICENSE` for full text.

Copyright 2026 Tico Internet LLC.

---

## Versioning

This project uses [Semantic Versioning](https://semver.org/). Current: **v1.0.0**.

- Tagged versions: `v1.0.0`, `v0.5.9`, `v0.5.0`...
- See `CHANGELOG.md` for what's in each version
- Use `make version` to check the current version
