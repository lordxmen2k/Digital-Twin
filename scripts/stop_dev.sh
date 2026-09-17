#!/usr/bin/env bash
# Stop the Digital Twin dev stack (keeps data volumes).
#
# To stop AND wipe all data:
#   bash scripts/wipe_dev.sh
#
# Equivalent native commands:
#   docker compose down
#   docker compose down -v

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_DIR"

if ! command -v docker &> /dev/null; then
  echo "✗ docker not found"
  exit 1
fi

echo "→ Stopping Digital Twin stack..."
docker compose down || {
  echo "✗ docker compose down failed"
  exit 1
}

echo ""
echo "==============================================="
echo "✓ Stopped"
echo "==============================================="
echo "  Data volumes PRESERVED (Postgres, Redis, Ollama, SearXNG)."
echo "  Next start: bash scripts/start_dev.sh"
echo ""
echo "  To wipe ALL data (fresh start next time):"
echo "    bash scripts/wipe_dev.sh"
echo "==============================================="
