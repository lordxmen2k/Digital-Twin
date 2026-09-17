#!/usr/bin/env bash
# One-time dev environment setup. After this, you only need:
#
#   bash scripts/start_dev.sh    # bring everything up
#   bash scripts/stop_dev.sh     # bring everything down
#   bash scripts/wipe_dev.sh     # stop + wipe all data
#
# What this does:
#   1. Verifies Docker + docker compose are installed
#   2. Verifies .env exists (creates from .env.example if missing)
#   3. Prints a reminder to edit .env with your real secrets
#
# It does NOT pull images or start containers — `start_dev.sh` does that.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_DIR"

# 1. Docker
if ! command -v docker &> /dev/null; then
  echo "✗ docker not found. Install Docker Desktop: https://www.docker.com/products/docker-desktop/"
  exit 1
fi
if ! docker compose version &> /dev/null; then
  echo "✗ docker compose plugin not found. Update Docker Desktop."
  exit 1
fi
echo "✓ docker $(docker --version | awk '{print $3}' | tr -d ',')"
echo "✓ docker compose $(docker compose version --short)"

# 2. .env
if [ ! -f .env ]; then
  if [ -f .env.example ]; then
    cp .env.example .env
    echo ""
    echo "→ Created .env from .env.example"
    echo ""
    echo "  ⚠ Edit .env and set at minimum:"
    echo "     JWT_SECRET          — random 64+ char string"
    echo "     TELEGRAM_BOT_TOKEN  — from @BotFather (optional, for the bot)"
    echo "     MINIMAX_API_KEY      — from platform.minimax.io (optional, for TTS)"
    echo ""
    echo "  Generate a JWT_SECRET with:"
    echo "     python -c \"import secrets; print(secrets.token_urlsafe(64))\""
    echo ""
    read -r -p "Press enter to continue (you can edit .env later)..."
  else
    echo "✗ No .env.example found in project root."
    exit 1
  fi
else
  echo "✓ .env exists"
fi

echo ""
echo "==============================================="
echo "✓ Setup complete"
echo "==============================================="
echo "  Next: bash scripts/start_dev.sh"
echo ""
echo "  That single command starts:"
echo "    - Postgres + pgvector  (port 5432)"
echo "    - Redis                (port 6379)"
echo "    - Ollama               (port 11434)"
echo "    - SearXNG              (port 8888)"
echo "    - Backend (FastAPI)    (port 8000)"
echo "    - Frontend (Next.js)   (port 3000)"
echo ""
echo "  To stop:    bash scripts/stop_dev.sh"
echo "  To reset:   bash scripts/start_dev.sh --reset  (wipes user data)"
echo "  To nuke:    bash scripts/wipe_dev.sh           (wipes everything)"
echo "==============================================="
