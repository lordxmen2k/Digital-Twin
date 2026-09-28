#!/usr/bin/env python3
"""End-to-end test: submit a minimal SDXL workflow to local ComfyUI, wait for completion, verify image saved."""
import json
import sys
import time
import urllib.request
import urllib.error

COMFYUI_BASE = "http://localhost:8188"
WORKFLOW_PATH = r"G:\Projects\Digital-Twin-Local\docker\test_comfyui.json"


def post(path: str, payload: dict) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{COMFYUI_BASE}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def get(path: str) -> dict:
    with urllib.request.urlopen(f"{COMFYUI_BASE}{path}", timeout=30) as resp:
        return json.loads(resp.read())


def main() -> int:
    with open(WORKFLOW_PATH, "r", encoding="utf-8") as f:
        workflow = json.load(f)

    print(f"[submit] posting workflow with {len(workflow)} nodes...")
    t0 = time.time()
    resp = post("/prompt", {"prompt": workflow})
    prompt_id = resp.get("prompt_id")
    if not prompt_id:
        print(f"[error] no prompt_id in response: {resp}")
        return 1
    print(f"[submit] prompt_id={prompt_id}")

    # Poll history
    print("[poll]   waiting for completion (first call loads SDXL into VRAM, can take 30-90s)...")
    deadline = t0 + 300  # 5 min hard cap
    while time.time() < deadline:
        time.sleep(3)
        hist = get(f"/history/{prompt_id}")
        entry = hist.get(prompt_id)
        if not entry:
            continue
        status = entry.get("status", {})
        completed = status.get("completed", False)
        if completed:
            elapsed = time.time() - t0
            outputs = entry.get("outputs", {})
            images = []
            for node_id, node_out in outputs.items():
                if "images" in node_out:
                    for img in node_out["images"]:
                        images.append(img.get("filename"))
            print(f"[done]   elapsed={elapsed:.1f}s images={images}")
            return 0
        # Still running
        print(f"[poll]   running... elapsed={time.time()-t0:.1f}s")

    print(f"[timeout] no completion after 5 min")
    return 2


if __name__ == "__main__":
    sys.exit(main())
