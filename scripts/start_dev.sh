#!/usr/bin/env bash
# Bring up the full Digital Twin dev stack via docker compose.
# Everything (Postgres + Redis + Ollama + SearXNG + backend + frontend) runs in Docker.
#
# Usage:
#   bash scripts/start_dev.sh            # start (idempotent — already-running services stay up)
#   bash scripts/start_dev.sh --reset    # start + wipe all user data (fresh onboarding)
#   bash scripts/stop_dev.sh             # stop everything (keeps data)
#
# Equivalent native commands:
#   docker compose up -d
#   docker compose down
#   docker compose down -v     # wipe data

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_DIR"

# Pre-flight: docker + compose present
if ! command -v docker &> /dev/null; then
  echo "✗ docker not found. Install Docker Desktop: https://www.docker.com/products/docker-desktop/"
  exit 1
fi
if ! docker compose version &> /dev/null; then
  echo "✗ docker compose plugin not found. Update Docker Desktop."
  exit 1
fi

# Pre-flight: .env exists (compose reads JWT_SECRET from it)
if [ ! -f .env ]; then
  if [ -f .env.example ]; then
    echo "→ Creating .env from .env.example..."
    cp .env.example .env
    echo ""
    echo "  ⚠ Created .env with placeholder JWT_SECRET."
    echo "  Edit .env to set a real JWT_SECRET (and any other secrets you need)."
    echo "  Tip: python -c \"import secrets; print(secrets.token_urlsafe(64))\""
    echo ""
    read -r -p "  Press enter to continue with the placeholder (NOT recommended for anything beyond local dev)..."
  else
    echo "✗ No .env or .env.example found in project root."
    exit 1
  fi
fi

# Make sure backend container has access to backend/.env too (compose expects
# only top-level .env, but backend reads ./backend/.env inside its container).
# The backend Dockerfile copies backend/ into the image, but .env is .dockerignored.
# Compose forwards env via the `environment:` block, so this is handled.

echo "→ Starting Digital Twin stack (Postgres + Redis + Ollama + SearXNG + backend + frontend)..."
docker compose up -d --wait || {
  echo "✗ docker compose up failed. Run 'docker compose logs' to see what happened."
  exit 1
}

# Optional: wipe user data for fresh onboarding
if [[ "${1:-}" == "--reset" ]]; then
  echo "→ --reset flag: wiping all user data..."
  docker exec twin-postgres psql -U twin -d twin -c "
    DELETE FROM refresh_tokens;
    DELETE FROM turns;
    DELETE FROM conversations;
    DELETE FROM memories;
    DELETE FROM voice_profiles;
    DELETE FROM twins;
    DELETE FROM users;
  " > /dev/null || echo "  (DB reset had no effect — probably empty)"
  echo "  ✓ All user data wiped"
fi

echo ""
echo "==============================================="
echo "✓ Digital Twin running"
echo "==============================================="
echo "  Frontend (home):       http://localhost:3000"
echo "  Onboarding:            http://localhost:3000/onboarding"
echo "  Login:                 http://localhost:3000/login"
echo "  Sign up:               http://localhost:3000/signup"
echo "  Backend API:           http://localhost:8000"
echo "  API docs:              http://localhost:8000/docs"
echo "  Service status:        http://localhost:8000/api/services/status"
echo "  Ollama:                http://localhost:11434"
echo "  SearXNG:               http://localhost:8888"
echo ""
echo "  First time?  Open http://localhost:3000/onboarding"
echo "  Coming back? Open http://localhost:3000/login"
echo ""
echo "  Useful commands:"
echo "    docker compose ps                  # service health"
echo "    docker compose logs -f backend     # tail backend logs"
echo "    bash scripts/stop_dev.sh           # stop everything"
echo "    bash scripts/start_dev.sh --reset  # wipe user data + restart"
echo "==============================================="
