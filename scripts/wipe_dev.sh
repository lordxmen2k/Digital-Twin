#!/usr/bin/env bash
# Stop the Digital Twin dev stack AND wipe all data volumes.
# Use this when you want to start completely fresh (next start_dev.sh will
# re-run all migrations on an empty DB).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_DIR"

echo "⚠ This will:"
echo "   - Stop all Digital Twin containers"
echo "   - DELETE all Postgres data (users, conversations, memories, twin config)"
echo "   - DELETE all Redis cache"
echo "   - DELETE all Ollama models (re-downloaded on next start)"
echo "   - DELETE all SearXNG config"
echo ""
read -r -p "Are you sure? (type 'yes' to confirm): " CONFIRM
if [ "$CONFIRM" != "yes" ]; then
  echo "Cancelled."
  exit 0
fi

docker compose down -v

echo ""
echo "==============================================="
echo "✓ Wiped"
echo "==============================================="
echo "  All data volumes deleted."
echo "  Next start: bash scripts/start_dev.sh"
echo "  (Ollama will re-download qwen2.5 on first boot — ~5GB, one-time)"
echo "==============================================="
