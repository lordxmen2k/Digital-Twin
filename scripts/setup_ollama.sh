#!/usr/bin/env bash
# OPTIONAL: Setup native Ollama (NOT needed if you're using the docker compose stack,
# which manages Ollama for you).
#
# Use this only if you want GPU-passthrough performance on Linux (compose on
# macOS/Windows runs Ollama on CPU). For native Ollama on a 4070 Super or any
# 12GB+ VRAM NVIDIA box.
#
# The compose stack already pulls qwen2.5:7b-instruct-q4_K_M and bge-large
# on first boot, so this script is only useful if you want to manage Ollama
# outside of Docker.
set -euo pipefail

echo "==============================================="
echo "Digital Twin — Native Ollama setup (GPU)"
echo "==============================================="
echo ""
echo "If you just want to run the app, skip this and run:"
echo "  bash scripts/setup_dev.sh     # first time only"
echo "  bash scripts/start_dev.sh     # start everything"
echo ""

# 1. Install Ollama
if ! command -v ollama &> /dev/null; then
  echo "→ Installing Ollama..."
  curl -fsSL https://ollama.com/install.sh | sh
  echo "✓ Ollama installed"
else
  echo "✓ Ollama already installed"
fi

# 2. Pull the LLM and embedding models
echo "→ Pulling Qwen 2.5 7B Instruct (Q4_K_M, ~5GB)..."
ollama pull qwen2.5:7b-instruct-q4_K_M

echo "→ Pulling bge-large embeddings (~671MB)..."
ollama pull bge-large

echo "✓ Models downloaded"

# 3. Start Ollama as a service (if not already running)
if ! pgrep -x ollama &> /dev/null; then
  echo "→ Starting Ollama service..."
  # Systemd
  if command -v systemctl &> /dev/null; then
    sudo systemctl enable ollama
    sudo systemctl start ollama
  else
    # Manual start
    nohup ollama serve > /tmp/ollama.log 2>&1 &
    sleep 3
  fi
  echo "✓ Ollama started"
else
  echo "✓ Ollama already running"
fi

# 4. Verify
echo "→ Health check..."
sleep 2
if curl -sf http://localhost:11434/api/tags &> /dev/null; then
  echo "✓ Ollama is responding at http://localhost:11434"
else
  echo "✗ Ollama not responding. Check logs at /tmp/ollama.log"
  exit 1
fi

echo ""
echo "==============================================="
echo "✓ Native Ollama ready"
echo "==============================================="
echo "To use native Ollama instead of the Docker one, edit docker-compose.yml"
echo "and remove the ollama service (or change OLLAMA_BASE_URL in .env)."
echo ""
echo "To use the Docker stack instead, just run:"
echo "  bash scripts/start_dev.sh"
echo "==============================================="
