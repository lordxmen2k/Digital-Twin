#!/usr/bin/env python3
"""Download SDXL + Juggernaut XL weights for ComfyUI.

Run inside the ComfyUI container (or as part of the Dockerfile build).
Idempotent: skips files that already exist with the expected size.
"""
import os
import urllib.request
import sys

URLS = {
    "sd_xl_base_1.0.safetensors": (
        "https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/"
        "resolve/main/sd_xl_base_1.0.safetensors"
    ),
    # Juggernaut XL v9 — photorealistic fine-tune.
    # Actual filename on HF: Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors
    # (with hyphens, _v2 suffix, RunDiffusionPhoto in the middle).
    "juggernautXL_v9.safetensors": (
        "https://huggingface.co/RunDiffusion/Juggernaut-XL-v9/"
        "resolve/main/Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors"
    ),
}

CKPT_DIR = os.environ.get("CKPT_DIR", "/root/ComfyUI/models/checkpoints")


def download_with_progress(url, dest):
    """Download url -> dest, printing progress every 50 MB."""
    print(f"[download] {url}", flush=True)
    print(f"[dest]     {dest}", flush=True)

    block_size = 1024 * 1024  # 1 MB
    downloaded = 0

    def reporthook(block_num, block_size_t, total_size):
        nonlocal downloaded
        downloaded = block_num * block_size_t
        if total_size > 0 and block_num % 50 == 0:
            pct = 100 * downloaded / total_size
            mb = downloaded / (1024 * 1024)
            total_mb = total_size / (1024 * 1024)
            print(f"  {mb:7.1f} / {total_mb:7.1f} MB  ({pct:5.1f}%)", flush=True)

    urllib.request.urlretrieve(url, dest, reporthook=reporthook)

    size_mb = os.path.getsize(dest) / (1024 * 1024)
    print(f"[done]     {os.path.basename(dest)} ({size_mb / 1024:.2f} GB)", flush=True)


def main() -> int:
    os.makedirs(CKPT_DIR, exist_ok=True)
    for name, url in URLS.items():
        dest = os.path.join(CKPT_DIR, name)
        if os.path.exists(dest) and os.path.getsize(dest) > 100 * 1024 * 1024:
            print(f"[skip]     {name} already exists at {dest}", flush=True)
            continue
        try:
            download_with_progress(url, dest)
        except Exception as e:
            print(f"[error]    {name}: {e}", file=sys.stderr, flush=True)
            return 1
    print("[all done]", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
