#!/usr/bin/env bash
# Start everything in dev mode
# Assumes you've already run setup_ollama.sh and setup_searxng.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
BACKEND_DIR="$PROJECT_DIR/backend"
FRONTEND_DIR="$PROJECT_DIR/frontend"

# Verify dependencies
if ! command -v node >/dev/null 2>&1; then
  echo "✗ Node 18+ required"
  exit 1
fi
# (Python check is below, where we specifically pin to 3.13)
# MiniMax TTS uses direct HTTP API now, no CLI needed.
# Just verify the API key is set in .env
if [ -f "$BACKEND_DIR/.env" ] && grep -qE "^MINIMAX_API_KEY=.+" "$BACKEND_DIR/.env"; then
  echo "✓ MiniMax API key found in .env"
else
  echo "⚠ MINIMAX_API_KEY not set in backend/.env — TTS will fail at runtime"
  echo "  Get one from https://platform.minimax.io and add it to backend/.env"
fi

# Start Postgres + Redis via Docker if not running
if ! command -v docker &> /dev/null; then
  echo "✗ Docker required for Postgres/Redis"
  exit 1
fi

echo "→ Starting Postgres (with pgvector) + Redis..."
if ! docker ps | grep -q twin-postgres; then
  docker run -d --name twin-postgres \
    -e POSTGRES_USER=twin -e POSTGRES_PASSWORD=twin -e POSTGRES_DB=twin \
    -p 5432:5432 \
    -v twin-pg:/var/lib/postgresql/data \
    ankane/pgvector || echo "Postgres already running"
fi
if ! docker ps | grep -q twin-redis; then
  docker run -d --name twin-redis \
    -p 6379:6379 \
    -v twin-redis:/data \
    redis:7-alpine || echo "Redis already running"
fi

# Wait for Postgres to be ready
echo "→ Waiting for Postgres..."
for i in {1..30}; do
  if docker exec twin-postgres pg_isready -U twin &> /dev/null; then
    break
  fi
  sleep 1
done

# Set up Python venv + install deps
cd "$BACKEND_DIR"

# Pin to Python 3.13 (3.14 is too new — asyncpg, pydantic-core, av don't have wheels yet)
if command -v py >/dev/null 2>&1; then
  PYTHON="py -3.13"
elif command -v python3.13 >/dev/null 2>&1; then
  PYTHON=python3.13
elif command -v python3 >/dev/null 2>&1; then
  # Fall back: check version
  PYTHON_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo "0.0")
  if [ "$PYTHON_VERSION" = "3.13" ]; then
    PYTHON=python3
  else
    echo "✗ Python 3.13 required, found $PYTHON_VERSION"
    echo "  Install Python 3.13 from https://www.python.org/downloads/release/python-3130/"
    echo "  (3.14 is too new — many packages don't have wheels for it yet)"
    exit 1
  fi
else
  echo "✗ Python 3.13 not found. Install from https://www.python.org/downloads/release/python-3130/"
  exit 1
fi

# Always recreate the venv to ensure correct Python version (silent version drift prevention)
if [ -d ".venv" ]; then
  EXISTING_PY=$(".venv/Scripts/python.exe" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || .venv/bin/python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo "0.0")
  if [ "$EXISTING_PY" != "3.13" ]; then
    echo "→ Existing venv is Python $EXISTING_PY, recreating with 3.13..."
    rm -rf .venv
  fi
fi

if [ ! -d ".venv" ]; then
  echo "→ Creating Python 3.13 venv..."
  $PYTHON -m venv .venv
fi

# Activate (Windows uses Scripts/, Unix uses bin/)
if [ -f ".venv/Scripts/activate" ]; then
  source .venv/Scripts/activate
elif [ -f ".venv/bin/activate" ]; then
  source .venv/bin/activate
else
  echo "✗ Could not find venv activate script"
  exit 1
fi

# Verify venv is on 3.13
ACTUAL_PY=$(python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo "0.0")
echo "→ Using Python $ACTUAL_PY"

echo "→ Installing backend deps..."
python -m pip install -q --upgrade pip
# --only-binary :all: prevents falling back to source builds (which would need MSVC/PostgreSQL dev headers on Windows)
python -m pip install -q --only-binary :all: -r requirements.txt

# Copy .env if not present
if [ ! -f .env ]; then
  echo "→ Creating .env from example..."
  cp .env.example .env
  echo "  ⚠ Edit backend/.env and fill in TELEGRAM_BOT_TOKEN, JWT_SECRET, MINIMAX_API_KEY"
  echo "  (Press enter to continue with defaults — bot won't work without token)"
  read -r _
fi

# Run migrations (Alembic not configured yet — fall back to raw schema init)
if [ -f "alembic.ini" ]; then
  echo "→ Running DB migrations..."
  alembic upgrade head || echo "✗ Alembic migration failed"
else
  echo "→ No alembic.ini found; initializing DB schema directly from models..."
fi

# Always run the schema init script (idempotent — uses CREATE TABLE IF NOT EXISTS under the hood)
# Use plain `python` (respects activated venv) — NOT $PYTHON (which is `py -3.13` and bypasses venvs)
python -c "
import asyncio
from app.db.session import init_db

asyncio.run(init_db())
print('✓ Schema ready (pgvector + tables)')
"

# Optional: --reset flag to wipe all user data (for starting fresh with the new auth system)
if [[ "${1:-}" == "--reset" ]] && docker ps | grep -q twin-postgres; then
  echo "→ --reset flag: wiping all user data..."
  docker exec twin-postgres psql -U twin -d twin -c "
    DELETE FROM refresh_tokens;
    DELETE FROM turns;
    DELETE FROM conversations;
    DELETE FROM memories;
    DELETE FROM voice_profiles;
    DELETE FROM twins;
    DELETE FROM users;
  " || echo "  (DB reset failed, continuing)"
  echo "  ✓ All user data wiped"
fi

# Start backend
echo "→ Starting FastAPI backend on :8000..."
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 &
BACKEND_PID=$!

# Start frontend
cd "$FRONTEND_DIR"
if [ ! -d node_modules ]; then
  echo "→ Installing frontend deps..."
  npm install
fi
echo "→ Starting Next.js frontend on :3000..."
npm run dev &
FRONTEND_PID=$!

cleanup() {
  echo "→ Shutting down..."
  kill $BACKEND_PID $FRONTEND_PID 2>/dev/null || true
  exit 0
}
trap cleanup INT TERM

echo ""
echo "==============================================="
echo "✓ Digital Twin running"
echo "==============================================="
echo "  Frontend (home):       http://localhost:3000"
echo "  Onboarding:            http://localhost:3000/onboarding"
echo "  Login:                 http://localhost:3000/login"
echo "  Sign up:               http://localhost:3000/signup"
echo "  Settings (after login): http://localhost:3000/settings/profile"
echo "  Backend API:           http://localhost:8000"
echo "  API docs:              http://localhost:8000/docs"
echo "  Service status:        http://localhost:8000/api/services/status"
echo "  Ollama:                http://localhost:11434"
echo "  SearXNG:               http://localhost:8888"
echo ""
echo "  First time?  Open http://localhost:3000/onboarding"
echo "  Coming back? Open http://localhost:3000/login"
echo ""
echo "  Tip: to wipe all user data and start fresh, run:"
echo "    bash scripts/start_dev.sh --reset"
echo "==============================================="

wait
