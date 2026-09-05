# Deployment Guide — Local 4070 Super (12GB VRAM)

This guide walks you through running the Digital Twin on a single NVIDIA RTX 4070 Super with 12GB VRAM. Total time: ~30-45 minutes for first-time setup.

## Hardware requirements

| Component | Minimum | Recommended |
|---|---|---|
| GPU | NVIDIA RTX 3060 (12GB) or better | **RTX 4070 Super (12GB)** |
| RAM | 16GB | 32GB |
| Disk | 30GB free | 50GB+ (for model cache) |
| OS | Ubuntu 22.04+ / macOS / Windows 11 WSL2 | Ubuntu 24.04 |
| Internet | Yes (for initial setup, then mostly offline) | — |

## Prerequisites (install once)

```bash
# 1. NVIDIA drivers (Ubuntu)
sudo apt update
sudo apt install -y nvidia-driver-550  # or latest
sudo reboot

# 2. Docker (for Postgres + Redis + SearXNG)
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
newgrp docker

# 3. Python 3.11-3.13 (NOT 3.14 — too new, many packages lack wheels)
sudo apt install -y python3.13 python3.13-venv python3-pip

# 4. Node.js 20+ (for the Next.js frontend)
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs

# 5. mcode-tools (for MiniMax TTS)
pip install mcode-tools
mcode-tools login  # follow device flow to authenticate
```

## Setup steps

### Step 1: Clone and configure the project

```bash
cd /opt  # or wherever you keep projects
git clone <your-repo> twin
cd twin
cp backend/.env.example backend/.env
```

### Step 2: Set up Ollama (local LLM + embeddings)

```bash
./scripts/setup_ollama.sh
```

This will:
- Install Ollama if not present
- Pull `qwen2.5:7b-instruct-q4_K_M` (~5GB)
- Pull `bge-large-en-v1.5` (~1.3GB)
- Start Ollama as a service
- Verify the models are loaded

**Total disk used: ~6.3GB in `~/.ollama`**

### Step 3: Set up SearXNG (local web search)

```bash
./scripts/setup_searxng.sh
```

Starts a SearXNG Docker container on port 8888. Test it: `curl http://localhost:8888` should return HTML.

### Step 4: Get a Telegram bot token

1. Open Telegram, search for `@BotFather`
2. Send `/newbot`
3. Follow the prompts to name your bot (e.g. "My Digital Twin")
4. Copy the token (looks like `1234567890:ABCdefGHIjklMNOpqrSTUvwxyz`)
5. Edit `backend/.env`:
   ```
   TELEGRAM_BOT_TOKEN=1234567890:ABCdefGHIjklMNOpqrSTUvwxyz
   TELEGRAM_BOT_USERNAME=YourBotUsername
   ```
6. Generate a random JWT secret:
   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(64))"
   ```
   Paste it into `JWT_SECRET` in `.env`.

### Step 5: Start everything

```bash
./scripts/start_dev.sh
```

This will:
- Start Postgres (with pgvector) + Redis in Docker
- Create the Python venv and install backend deps
- Run DB migrations (auto-creates schema)
- Start the FastAPI backend on :8000
- Start the Next.js frontend on :3000

### Step 6: Create your twin

1. Open `http://localhost:3000` in your browser
2. Click "Create your twin"
3. Walk through the 5-minute questionnaire
4. Pick a voice
5. Send `/start` to your bot in Telegram
6. Click "I've sent /start" to link your account
7. Send your twin a voice message on Telegram
8. 🎉

## Daily use

After first-time setup, you only need:

```bash
./scripts/start_dev.sh
```

Stops everything: `Ctrl+C` in the terminal where you started it.

## Production deployment (optional)

For running 24/7 on a server (Vast.ai, RunPod, your own box), see the production checklist in `PRODUCTION.md` (TODO). For now, the dev setup is fine for solo use.

## Troubleshooting

### "Ollama not responding"
- Check `systemctl status ollama`
- Restart: `sudo systemctl restart ollama`
- Check logs: `journalctl -u ollama -f`

### "CUDA out of memory"
- 4070 Super has 12GB. Qwen 7B Q4 + bge-large = ~6.3GB. Should fit.
- If you see OOM: stop other GPU processes (`nvidia-smi`)
- For a 14B model, you'll need 16GB+ VRAM (use 4070 Ti Super, 4080, or rent a 24GB A5000)

### "TTS call failed"
- Check `mcode-tools auth` to ensure you're logged in
- The TTS service has rate limits; if you hit them, back off for 1-2 minutes

### "SearXNG blocked / captcha"
- The default config uses DuckDuckGo + Brave + Startpage. If these captcha, switch to:
  ```yaml
  # In searxng/settings.yml
  engines:
    - name: duckduckgo
      disabled: true
    - name: wikipedia
      disabled: false  # No captcha, but only Wikipedia
  ```
- Or upgrade SearXNG and configure proxies

### "Postgres connection refused"
- `docker ps` — is `twin-postgres` running?
- `docker logs twin-postgres` — any errors?
- Restart: `docker restart twin-postgres`

### "Telegram bot doesn't reply"
- Check the backend logs for errors
- Verify the bot token is correct in `.env`
- Make sure you sent `/start` to the bot (this registers the user in our DB)
- If using polling mode (default), check that port 8000 is accessible to the bot

## Performance expectations

On a 4070 Super (12GB):

| Operation | Latency |
|---|---|
| Whisper transcription (30s audio, CPU) | 3-5s |
| Ollama Qwen 7B (200 tokens response) | 2-4s |
| MiniMax TTS (5-10s reply) | 1-3s |
| Memory recall (vector search) | <100ms |
| **End-to-end (voice → reply)** | **6-12s** |

Concurrent users:
- 1 user: snappy
- 5 users: still good
- 10 users: 8-15s response time
- 20+ users: queueing needed, consider scaling out

## Backups

The only thing you really need to back up is Postgres. The model files can be re-pulled.

```bash
# Backup
docker exec twin-postgres pg_dump -U twin twin > twin-backup-$(date +%Y%m%d).sql

# Restore
cat twin-backup-YYYYMMDD.sql | docker exec -i twin-postgres psql -U twin -d twin
```

## Cost (monthly, for solo use)

| Item | Cost |
|---|---|
| Electricity (4070 Super, 220W, 24/7) | ~$22 |
| MiniMax TTS (your personal use, ~30 min/day) | ~$9 |
| **Total** | **~$31/mo** |

Add a Pro subscriber at $9.99/mo and you're break-even. Add 5 Pro subscribers and you're profitable.

## First run — the user flow

Once everything is running (after `bash scripts/start_dev.sh`):

1. **Open http://localhost:3000** — the landing page
2. **Click "Create your twin"** — runs you through the onboarding wizard:
   - **Questionnaire** (~5 min, 5 rounds of questions)
   - **Voice picker** — listen to samples, pick one
   - **Connect Telegram** *(optional)* — link your Telegram user ID so your twin can reach you on Telegram. Skip if you don't want it.
   - **Save your twin** — enter email + password to create your account
3. **You're in!** You'll be redirected to `/settings/profile`

### Coming back

Open http://localhost:3000/login and enter your email + password. JWT cookies last 1 day, refresh tokens last 30 days.

### What you can do in Settings

| Page | What it does |
|---|---|
| `/settings/profile` | Edit your name, link Telegram, see account info |
| `/settings/persona` | View and regenerate your twin's persona |
| `/settings/voice` | Change your twin's voice |
| `/settings/memories` | See everything your twin remembers about you (and forget any of it) |
| `/settings/conversations` | Browse past conversations and read transcripts |

### CLI tools

```bash
cd backend && source .venv/bin/activate  # or .venv\Scripts\activate on Windows

# List all users
python -m app.cli list-users

# Reset a password (forgot it? you can always set a new one)
python -m app.cli set-password you@example.com newpassword123

# Link a Telegram user ID to an account from the CLI
python -m app.cli link-telegram you@example.com 123456789

# Wipe a user (DANGEROUS)
python -m app.cli delete-user you@example.com
```

### Wiping everything and starting over

```bash
# Stop the dev server (Ctrl+C), then:
bash scripts/start_dev.sh --reset
```

This wipes all users, twins, conversations, memories, and refresh tokens from the DB. The schema and containers stay. You can re-do onboarding from scratch.

### Troubleshooting auth

- **"Not authenticated" on /api/settings/***: cookie missing or expired. Log in again.
- **"401 Unauthorized" after a long break**: refresh token expired (30 days). Log in again.
- **Cookies not being sent cross-origin**: make sure CORS is configured. By default it allows `http://localhost:3000`. Add your domain to `cors_origins` in `backend/.env`.
