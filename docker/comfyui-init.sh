#!/bin/bash
# ComfyUI init script — runs on first container boot
# 1. Installs missing Python deps (blake3 needed for SQLite DB)
# 2. Downloads SDXL base + realistic fine-tunes if not already present.
#
# Models:
#   sd_xl_base_1.0.safetensors   — official SDXL base (6.94 GB)
#   juggernautXL_v9.safetensors  — photorealistic fine-tune (6.5 GB)
#
# These are skipped on subsequent boots (idempotent).
set -e

# Install blake3 (ComfyUI's new SQLite DB needs it; the slim image
# ships without it). Idempotent.
echo "[comfyui-init] Installing blake3 (ComfyUI SQLite DB dep)..."
/usr/bin/python3 -m pip install --quiet --no-cache-dir blake3 2>&1 | tail -3 || \
    echo "[comfyui-init] WARN: blake3 install failed, ComfyUI may not start"

CKPT_DIR="/home/user/ComfyUI/models/checkpoints"

mkdir -p "$CKPT_DIR"

cd "$CKPT_DIR"

# SDXL Base 1.0 (official Stability AI)
if [ ! -f "sd_xl_base_1.0.safetensors" ]; then
  echo "[comfyui-init] Downloading SDXL Base 1.0 (~7GB, one-time)..."
  wget -q --show-progress \
    "https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/resolve/main/sd_xl_base_1.0.safetensors"
  echo "[comfyui-init] SDXL Base downloaded."
else
  echo "[comfyui-init] SDXL Base already present, skipping."
fi

# Juggernaut XL v9 — photorealistic fine-tune (optional but recommended)
if [ ! -f "juggernautXL_v9.safetensors" ]; then
  echo "[comfyui-init] Downloading Juggernaut XL v9 (photorealistic fine-tune, ~6.5GB)..."
  wget -q --show-progress \
    "https://huggingface.co/RunDiffusion/Juggernaut-XL-v9/resolve/main/juggernautXL_v9.safetensors"
  echo "[comfyui-init] Juggernaut XL downloaded."
else
  echo "[comfyui-init] Juggernaut XL already present, skipping."
fi

echo "[comfyui-init] Done."
