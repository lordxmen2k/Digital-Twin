#!/usr/bin/env bash
# One-time dev environment setup.
# After this, use `start_dev.sh` to run or `make test` to test.
#
# What it does:
#   1. Starts Docker containers (Postgres + Redis) if not running
#   2. Creates the Python venv and installs backend deps
#   3. Copies .env.example → .env if .env doesn't exist
#   4. Runs Alembic migrations to create/update the schema
#
# Use this:
#   - First time you set up the project
#   - After pulling new changes that added dependencies
#   - After deleting the venv
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
BACKEND_DIR="$PROJECT_DIR/backend"

cd "$BACKEND_DIR"

# 1. Start Docker containers
if ! command -v docker &> /dev/null; then
  echo "✗ Docker required for Postgres/Redis"
  exit 1
fi

if ! docker ps 2>/dev/null | grep -q twin-postgres; then
  echo "→ Starting Postgres (with pgvector)..."
  docker run -d --name twin-postgres \
    -e POSTGRES_USER=twin -e POSTGRES_PASSWORD=twin -e POSTGRES_DB=twin \
    -p 5432:5432 \
    -v twin-pg:/var/lib/postgresql/data \
    ankane/pgvector || echo "  (Postgres already running)"
fi

if ! docker ps 2>/dev/null | grep -q twin-redis; then
  echo "→ Starting Redis..."
  docker run -d --name twin-redis \
    -p 6379:6379 \
    -v twin-redis:/data \
    redis:7-alpine || echo "  (Redis already running)"
fi

# Wait for Postgres
echo "→ Waiting for Postgres..."
for i in {1..30}; do
  if docker exec twin-postgres pg_isready -U twin &> /dev/null; then
    break
  fi
  sleep 1
done

# 2. Set up Python (pin to 3.13 like start_dev.sh)
if command -v py >/dev/null 2>&1; then
  PYTHON="py -3.13"
elif command -v python3.13 >/dev/null 2>&1; then
  PYTHON=python3.13
elif command -v python3 >/dev/null 2>&1; then
  PYTHON_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor})' 2>/dev/null || echo "0.0")
  if [ "$PYTHON_VERSION" = "3.13" ]; then
    PYTHON=python3
  else
    echo "✗ Python 3.13 required, found $PYTHON_VERSION"
    exit 1
  fi
else
  echo "✗ Python 3.13 not found"
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "→ Creating Python 3.13 venv..."
  $PYTHON -m venv .venv
fi

# Activate
if [ -f ".venv/Scripts/activate" ]; then
  source .venv/Scripts/activate
elif [ -f ".venv/bin/activate" ]; then
  source .venv/bin/activate
fi

echo "→ Installing backend deps..."
python -m pip install -q --upgrade pip
python -m pip install -q --only-binary :all: -r requirements.txt

# 3. Copy .env if needed
if [ ! -f .env ]; then
  echo "→ Creating .env from example..."
  cp .env.example .env
  echo "  ⚠ Edit backend/.env: set TELEGRAM_BOT_TOKEN, JWT_SECRET, MINIMAX_API_KEY"
fi

# 4. Run migrations
echo "→ Running Alembic migrations..."
python -c "
import asyncio
from app.db.session import init_db
asyncio.run(init_db())
" || echo "  (pgvector setup failed)"
alembic upgrade head || echo "  (Migration failed — try 'make migrate-stamp' if upgrading from v0.5.x)"

echo ""
echo "==============================================="
echo "✓ Setup complete"
echo "==============================================="
echo "  Next steps:"
echo "  1. Edit backend/.env to set your real API keys"
echo "  2. Run 'make run' to start the dev stack"
echo "  3. Run 'make test' to run the test suite"
echo "==============================================="
