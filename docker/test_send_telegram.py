#!/usr/bin/env python3
"""Generate an image via local ComfyUI and send it to a Telegram chat via the bot's token.

Tests the photo-sending path end-to-end without going through the bot's process_turn flow.
"""
import json
import sys
import time
import urllib.request
import urllib.error

COMFYUI_BASE = "http://localhost:8188"
TELEGRAM_BOT_TOKEN = "8610707908:AAHc_y7I2mKA-t02dvdiDnlPGeKw82Z8IyE"
TELEGRAM_CHAT_ID = 8650675106


def comfy_submit(workflow: dict) -> str:
    data = json.dumps({"prompt": workflow}).encode("utf-8")
    req = urllib.request.Request(
        f"{COMFYUI_BASE}/prompt",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())["prompt_id"]


def comfy_wait(prompt_id: str, timeout_s: int = 180) -> dict:
    """Poll /history until done; return the entry."""
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        time.sleep(2)
        with urllib.request.urlopen(f"{COMFYUI_BASE}/history/{prompt_id}", timeout=30) as resp:
            hist = json.loads(resp.read())
        entry = hist.get(prompt_id)
        if entry and entry.get("status", {}).get("completed"):
            return entry
        print(f"  [comfyui] still running... elapsed={time.time()-t0:.1f}s", flush=True)
    raise TimeoutError(f"comfyui timed out after {timeout_s}s")


def comfy_download(filename: str, subfolder: str = "", type_: str = "output") -> bytes:
    qs = f"filename={filename}&subfolder={subfolder}&type={type_}"
    with urllib.request.urlopen(f"{COMFYUI_BASE}/view?{qs}", timeout=60) as resp:
        return resp.read()


def telegram_send_photo(chat_id: int, photo_bytes: bytes, caption: str) -> dict:
    """Send a photo via Telegram Bot API sendPhoto (multipart)."""
    import http.client
    import mimetypes
    import uuid

    boundary = uuid.uuid4().hex
    body = []
    # caption as JSON field
    body.append(f"--{boundary}".encode())
    body.append(b"Content-Disposition: form-data; name=\"chat_id\"")
    body.append(b"")
    body.append(str(chat_id).encode())
    body.append(f"--{boundary}".encode())
    body.append(b"Content-Disposition: form-data; name=\"caption\"")
    body.append(b"")
    body.append(caption.encode())
    body.append(f"--{boundary}".encode())
    body.append(
        b"Content-Disposition: form-data; name=\"photo\"; filename=\"test.png\""
    )
    body.append(b"Content-Type: image/png")
    body.append(b"")
    body.append(photo_bytes)
    body.append(f"--{boundary}--".encode())
    body.append(b"")
    payload = b"\r\n".join(body)

    conn = http.client.HTTPSConnection("api.telegram.org", timeout=30)
    conn.request(
        "POST",
        f"/bot{TELEGRAM_BOT_TOKEN}/sendPhoto",
        body=payload,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    resp = conn.getresponse()
    return json.loads(resp.read())


def main() -> int:
    workflow = {
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": 7,
                "steps": 18,
                "cfg": 7,
                "sampler_name": "euler",
                "scheduler": "normal",
                "denoise": 1.0,
                "model": ["4", 0],
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["12", 0],
            },
        },
        "4": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": "juggernautXL_v9.safetensors"},
        },
        "6": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": "a vibrant red rose in soft morning light, dewdrops on petals, photorealistic, ultra detailed, 8k",
                "clip": ["4", 1],
            },
        },
        "7": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": "blurry, low quality", "clip": ["4", 1]},
        },
        "8": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["3", 0], "vae": ["4", 2]},
        },
        "9": {
            "class_type": "SaveImage",
            "inputs": {"filename_prefix": "telegram_test", "images": ["8", 0]},
        },
        "12": {
            "class_type": "EmptyLatentImage",
            "inputs": {"batch_size": 1, "height": 1024, "width": 1024},
        },
    }

    print("[1/3] Submitting workflow to ComfyUI...", flush=True)
    t0 = time.time()
    prompt_id = comfy_submit(workflow)
    print(f"[1/3] prompt_id={prompt_id}", flush=True)

    print("[2/3] Waiting for completion...", flush=True)
    entry = comfy_wait(prompt_id)
    elapsed = time.time() - t0
    outputs = entry.get("outputs", {})
    img_filename = None
    for node_out in outputs.values():
        if "images" in node_out and node_out["images"]:
            img_filename = node_out["images"][0]["filename"]
            break
    if not img_filename:
        print(f"[error] no images in output: {outputs}")
        return 1
    print(f"[2/3] done in {elapsed:.1f}s — {img_filename}", flush=True)

    print("[3/3] Downloading image and sending to Telegram...", flush=True)
    photo_bytes = comfy_download(img_filename)
    print(f"[3/3] downloaded {len(photo_bytes)} bytes", flush=True)

    caption = (
        f"Test image from local ComfyUI ({elapsed:.1f}s).\n\n"
        f"This is a direct bot-token send (bypasses process_turn) — confirms "
        f"photo upload works. Did you receive it?"
    )
    resp = telegram_send_photo(TELEGRAM_CHAT_ID, photo_bytes, caption)
    if resp.get("ok"):
        msg_id = resp["result"]["message_id"]
        print(f"[done] Telegram message_id={msg_id}", flush=True)
        return 0
    else:
        print(f"[error] Telegram API: {resp}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
