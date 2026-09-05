# Digital Twin — Project Plan

**Status:** In progress
**Last updated:** 2026-09-04

A voice-first AI companion that lives in Telegram. The twin learns the user's personality through a one-time questionnaire and gets MORE like them the more they talk. All AI runs locally on a single RTX 4070 Super (12GB VRAM); only TTS hits the MiniMax API.

---

## What we're building (v1)

- **Web onboarding** (5-8 min, Next.js): 5-step wizard — name your twin, do the personality questionnaire, pick a voice, connect Telegram
- **Telegram bot** (daily-use interface): voice I/O, /commands, voice switching, memory
- **Persona engine** (local Qwen 2.5 7B): generates the twin's "brain" from questionnaire answers
- **Learning loop** (local bge-large embeddings): every conversation updates the twin's understanding of the user
- **Voice output** (MiniMax TTS, with F0 brute-force matching for consistency)
- **Voice input** (local faster-whisper on CPU)
- **Web search** (local SearXNG when needed for "what's the weather" type queries)

## What we are NOT building (v1)

- Multi-voice profile switching (just permanent voice switching for now)
- Twin-initiated voice messages (Plus tier feature)
- Family/multi-user accounts
- Image avatar for the twin
- Stripe subscription / paid tiers
- Mobile app

---

## Repo structure

```
twin_project/
├── backend/                  # FastAPI + Telegram bot
│   ├── app/
│   │   ├── api/              # REST endpoints (for web onboarding)
│   │   ├── bot/              # Telegram bot (python-telegram-bot)
│   │   ├── core/             # Config, logging, settings
│   │   ├── db/               # SQLAlchemy models, migrations
│   │   ├── services/         # Business logic
│   │   │   ├── persona.py    # Persona generation + learning loop
│   │   │   ├── memory.py     # Vector store (pgvector)
│   │   │   ├── voice_out.py  # MiniMax TTS integration
│   │   │   ├── voice_in.py   # faster-whisper ASR
│   │   │   ├── llm.py        # Ollama client (Qwen 7B)
│   │   │   ├── search.py     # SearXNG client
│   │   │   └── twin.py       # Main twin conversation orchestrator
│   │   └── main.py           # FastAPI entry
│   ├── alembic/              # DB migrations
│   ├── pyproject.toml
│   ├── requirements.txt
│   └── README.md
├── frontend/                 # Next.js web onboarding
│   ├── app/                  # App router pages
│   ├── components/           # React components
│   ├── public/               # Static assets
│   ├── package.json
│   └── README.md
├── scripts/                  # One-shot setup scripts
│   ├── setup_ollama.sh       # Pull Qwen 7B + bge-large
│   ├── setup_searxng.sh      # Start SearXNG container
│   ├── start_dev.sh          # Start everything for dev
│   └── deploy.sh             # Production deploy
├── tests/                    # Pytest tests
├── docs/
│   ├── ARCHITECTURE.md
│   ├── DEPLOYMENT.md
│   ├── USER_GUIDE.md
│   └── DEVELOPMENT.md
├── MINIMAX_AUDIT.md          # Capability audit
└── README.md
```

---

## Build phases

### Phase 1: Foundation (Days 1-2)
- [ ] Backend skeleton: FastAPI + Postgres + pgvector + Redis
- [ ] Ollama + Qwen 7B + bge-large pulled and serving
- [ ] faster-whisper running on CPU
- [ ] MiniMax TTS wrapper with F0 matching
- [ ] DB schema: users, twins, persona, conversations, memories, voice_profiles

### Phase 2: Web Onboarding (Days 2-3)
- [ ] Next.js app with 5-step wizard
- [ ] Questionnaire flow (15-20 questions, conversational)
- [ ] Voice picker (6-8 curated voices, sample audio inline)
- [ ] Telegram OAuth/Login Widget integration
- [ ] POST to backend, triggers persona generation

### Phase 3: Persona + Memory (Days 3-4)
- [ ] Persona generation: questionnaire answers → structured persona prompt
- [ ] Memory system: every conversation chunked + embedded + stored
- [ ] Recall: at conversation start, pull relevant memories via vector search
- [ ] Learning: extract signals from rated conversations, update persona

### Phase 4: Telegram Bot (Days 4-5)
- [ ] python-telegram-bot scaffold
- [ ] Voice message handler: download → ASR → twin → TTS → reply audio
- [ ] /help, /chat, /voice, /voices, /forget, /memory, /stats, /settings, /upgrade
- [ ] Voice switching (temporary + permanent)

### Phase 5: Integration + Testing (Days 5-6)
- [ ] End-to-end test: web onboarding → Telegram first message → conversation flow
- [ ] Load test: 10 concurrent users on 4070 Super
- [ ] Voice quality test: F0 stability across 50 turns
- [ ] Bug bash

### Phase 6: Documentation + Run Guide (Day 6)
- [ ] Deployment guide for user's 4070 Super
- [ ] Run scripts: setup, start, stop, update
- [ ] User guide for the web onboarding
- [ ] Architecture diagram

---

## Cost model (v1, just the user)

| Item | Monthly |
|---|---|
| Electricity (4070 Super, 24/7, ~220W) | ~$22 |
| MiniMax TTS (~30 min/day for personal use) | ~$9 |
| **Total** | **~$31/mo** |

Break-even: 1-2 paying Pro users ($9.99/mo).

## Concurrency limit

- 1-5 concurrent users: snappy
- 5-10: 5-8s response time
- 10-15: 10-15s
- 20+: needs second GPU or queueing

For v1 (user + ~20 beta friends): single 4070 Super is plenty.

---

## Open questions (resolved)

| Question | Decision |
|---|---|
| Stack | Local-first: Qwen 7B, bge-large, faster-whisper, SearXNG; MiniMax only for TTS |
| Hardware | Single RTX 4070 Super (12GB VRAM) |
| Target user (v1) | Just the user + ~20 beta friends (techies) |
| Platform | Telegram only for v1 |
| Voice switching | Permanent switch in v1, multi-profile in v2 |
| Onboarding | Web (Next.js), 5-8 min |
| Paid tiers | Skip for v1, focus on getting it working for self first |

## Still to decide

- Voice list: 6-8 curated reliable voices, or all 332?
- Web search: enabled by default, or opt-in per message?
- Memory retention: keep everything forever, or expire after N days?
- Should the twin have a "mood" that changes based on conversation tone?
