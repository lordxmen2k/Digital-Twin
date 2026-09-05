# Quick Start Guide — Digital Twin v1.0.0

This guide walks you from a fresh checkout to talking with your twin
in under 30 minutes (depending on how long model downloads take).

---

## 0. Prerequisites

You need:
- **Windows 10/11** with **WSL 2** OR native Linux/macOS
- **Docker Desktop** (for Postgres + Redis containers)
- **Python 3.11–3.13** (NOT 3.14 — no wheels for many deps)
- **Node.js 20+** (for the Next.js frontend)
- **NVIDIA RTX 30/40-series GPU** (8GB+ VRAM recommended, 12GB for best perf)
- **Ollama** — https://ollama.com (for the local LLM)
- **MiniMax API key** — https://platform.minimax.io (for TTS, has a free tier)
- **Telegram bot token** — get one from [@BotFather](https://t.me/BotFather) (5 min, free)

---

## 1. Pull the project

```bash
git clone https://github.com/lordxmen2k/Digital-Twin.git digital-twin
cd digital-twin
```

---

## 2. Run setup (one-time, ~15 min)

```bash
bash scripts/setup_dev.sh
```

This will:
- Start Postgres + Redis containers
- Create a Python 3.13 venv
- Install backend dependencies
- Copy `.env.example` → `.env`
- Run Alembic migrations

---

## 3. Pull the AI models (one-time, ~10 min)

```bash
bash scripts/setup_ollama.sh
```

This pulls:
- `qwen2.5:7b-instruct-q4_K_M` (~4.5 GB) — the local LLM
- `bge-large` (~1.3 GB) — the embedding model for memory

---

## 4. Start SearXNG (one-time, for web search)

```bash
bash scripts/setup_searxng.sh
```

This starts the SearXNG container on port 8888. It's used for "what's
the weather in Paris" type queries.

---

## 5. Edit your `.env`

```bash
nano backend/.env
```

Required values:

```bash
# Telegram bot
TELEGRAM_BOT_TOKEN=1234567890:ABCDefGHIjklMNOpqrSTUvwxyz

# MiniMax (TTS)
MINIMAX_API_KEY=eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9...

# JWT secret (generate fresh)
JWT_SECRET=$(python -c "import secrets; print(secrets.token_urlsafe(64))")
```

Optional but recommended:
```bash
# Run the app in dev mode (more verbose logs, no caching)
APP_ENV=dev
```

---

## 6. Start the dev stack

```bash
bash scripts/start_dev.sh
```

This starts:
- FastAPI backend on http://localhost:8000
- Next.js frontend on http://localhost:3000
- Postgres on port 5432
- Redis on port 6379
- SearXNG on port 8888

The Telegram bot also starts in polling mode.

---

## 7. Create your account

1. Open http://localhost:3000
2. Click "Get started"
3. Go through the 5-round onboarding questionnaire (~5 min)
4. Pick a voice (try a few!)
5. Optionally link your Telegram (optional for now)
6. Create an account (email + password)
7. You land in the dashboard

---

## 8. Link Telegram (5 min)

1. Open the Telegram app
2. Search for your bot (the username you set in BotFather)
3. Send `/start`
4. The bot replies with a welcome and your Telegram user ID
5. Copy that ID into the web app at http://localhost:3000/settings/profile
6. Click "Link Telegram"
7. Now you can talk to your twin on Telegram!

---

## 9. Talk to your twin

### Via Telegram
Send a voice or text message to your bot. It will respond in voice.

### Via the web app
Go to http://localhost:3000/chat (or wherever the chat UI is — check
the nav) and type. For voice, use Telegram.

---

## 10. (Optional) Configure

- **Settings** → http://localhost:3000/settings
  - Edit profile, change voice, view/edit memories, browse conversations
- **Help** → http://localhost:3000/help
- **Privacy** → http://localhost:3000/privacy
- **Status** → http://localhost:3000/status (live health check)

---

## Troubleshooting

### "Connection refused" on http://localhost:8000
The backend didn't start. Check the terminal output for errors.
Most common: `JWT_SECRET` not set, or Postgres not running.

### "Failed to fetch" in the browser
Same as above — the backend isn't running. Check `bash scripts/start_dev.sh` output.

### Telegram bot doesn't respond
1. Check that `TELEGRAM_BOT_TOKEN` is correct in `.env`
2. Make sure the bot isn't already running elsewhere (only one instance at a time)
3. Check the backend logs for "telegram polling started"

### Ollama is slow
Make sure you're running Ollama with GPU support. Test with:
```bash
ollama run qwen2.5:7b-instruct-q4_K_M "hi"
```
If that's slow, check that your GPU is detected: `nvidia-smi`.

### First TTS call is slow
MiniMax TTS has a cold start. The first call after start-up may take
5-10 seconds. After that it's <1s for short messages.

### MiniMax API returns 401
Wrong API key. Get a new one from https://platform.minimax.io

### All my changes are gone after restart
Your data is in Postgres, which is in a Docker volume. It survives
restarts. If you ran `bash scripts/start_dev.sh --reset`, it wiped
the data — that's expected.

### I want to start fresh
```bash
bash scripts/start_dev.sh --reset
```
This drops all user data and re-runs migrations. **Destructive.**

---

## Next steps

- **Read the architecture** at `docs/ARCHITECTURE.md` if you want to understand how it works
- **Read the deployment guide** at `docs/DEPLOYMENT.md` if you want to run this for friends
- **Check the changelog** at `CHANGELOG.md` to see what's new
- **Report a bug** — open an issue on GitHub

Welcome to your Digital Twin!
