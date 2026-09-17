#!/usr/bin/env bash
# OPTIONAL: Standalone SearXNG setup (NOT needed if you're using the docker
# compose stack, which manages SearXNG for you at http://localhost:8888).
#
# Use this only if you want to run SearXNG independently of the compose
# stack — e.g., to mount a custom settings.yml or run it on a different host.
set -euo pipefail

if ! command -v docker &> /dev/null; then
  echo "✗ Docker not installed. Install from https://docs.docker.com/engine/install/"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SEARXNG_DIR="$SCRIPT_DIR/../searxng"

mkdir -p "$SEARXNG_DIR"

# If a previous container exists, remove it (clean slate)
if docker ps -a --format '{{.Names}}' | grep -q '^searxng$'; then
  echo "→ Removing existing searxng container..."
  docker rm -f searxng &> /dev/null || true
fi

# Generate a strong secret key (32-byte hex = 64 chars)
SECRET_KEY=$(openssl rand -hex 32 2>/dev/null || head -c 64 /dev/urandom | xxd -p -c 64)
echo "→ Generated SearXNG secret key (${#SECRET_KEY} chars)"

# SearXNG settings: limit to engines that don't captcha aggressively
cat > "$SEARXNG_DIR/settings.yml" <<EOF
use_default_settings: true

server:
  # The official image listens on 8080 by default. We map host:8888 -> container:8080.
  # Don't override port here unless you also adjust the docker run -p flag.
  bind_address: "0.0.0.0"
  secret_key: "${SECRET_KEY}"
  limiter: false
  image_proxy: false

search:
  default_lang: "en"
  safe_search: 1
  autocomplete: ""
  formats:
    - json
    - csv

engines:
  - name: duckduckgo
    disabled: false
  - name: brave
    disabled: false
  - name: startpage
    disabled: false
  - name: wikipedia
    disabled: false
EOF

# Start container
# Note: the official searxng/searxng image listens on port 8080 INSIDE the container.
# We map host 8888 → container 8080 so it doesn't clash with anything else.
echo "→ Starting SearXNG container..."
docker run -d \
  --name searxng \
  --restart unless-stopped \
  -p 8888:8080 \
  -v "$SEARXNG_DIR:/etc/searxng" \
  searxng/searxng:latest

# Wait for SearXNG to be ready
echo "→ Waiting for SearXNG to be ready..."
READY=0
for i in {1..30}; do
  sleep 2
  if curl -sf -m 5 http://localhost:8888/ &> /dev/null; then
    READY=1
    break
  fi
  # Check if container died
  if ! docker ps --format '{{.Names}}' | grep -q '^searxng$'; then
    echo ""
    echo "✗ SearXNG container crashed. Logs:"
    docker logs searxng 2>&1 | tail -20
    exit 1
  fi
  echo "  ...still waiting ($((i*2))s)"
done

if [ "$READY" -ne 1 ]; then
  echo ""
  echo "✗ SearXNG did not respond after 60s. Logs:"
  docker logs searxng 2>&1 | tail -20
  exit 1
fi

# Verify the JSON endpoint works (this is the real test)
echo "→ Testing JSON search endpoint..."
if curl -sf -m 10 "http://localhost:8888/search?q=test&format=json" &> /dev/null; then
  echo "✓ SearXNG JSON search is working"
else
  echo "⚠ SearXNG is up but JSON search returned non-200 (this may be a captcha/limiter issue)"
  echo "  The app will still work, but searches may fail until captchas pass."
fi

echo ""
echo "==============================================="
echo "✓ SearXNG is up at http://localhost:8888"
echo "==============================================="
