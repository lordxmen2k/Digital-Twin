#!/usr/bin/env bash
# Setup script for the 4070 Super (or any 12GB+ VRAM NVIDIA box)
# Run once after cloning the repo
set -euo pipefail

echo "==============================================="
echo "Digital Twin — Local setup for 4070 Super"
echo "==============================================="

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
echo "✓ Local LLM + embeddings ready"
echo "==============================================="
echo "Next:"
echo "  1. Run scripts/setup_searxng.sh to install SearXNG"
echo "  2. Copy backend/.env.example to backend/.env and fill in values"
echo "  3. Run scripts/start_dev.sh to launch everything"
echo "==============================================="
