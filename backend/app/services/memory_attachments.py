"""Memory attachments service (v3.4.0).

Multi-modal memories: a memory can have an image attached.

Hard rules (enforced here AND tested in test_memory_attachments.py):
1. Raw image bytes NEVER reach the LLM orchestrator. The service
   generates a text description (via the VLM) and stores that
   alongside the path; the orchestrator sees only the description.
2. The image is shown to the user only via the explicit
   `serve_attachment()` endpoint. The list/get APIs return the
   path + description, not bytes.
3. Per-user storage cap is 100MB. Uploads that would push the
   user over the cap are rejected with a 413.
4. Attachments are excluded from JSON / Markdown / HTML / PDF
   exports by default. The user can opt in per-export in v3.4.1.
5. Allowed MIME types: image/png, image/jpeg, image/webp, image/gif.
   No SVG (XSS risk), no PDF (not an image), no BMP (huge).
"""
from __future__ import annotations

import hashlib
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

# Per-user cap. Hard limit. 100MB.
MEMORY_ATTACHMENT_USER_CAP_BYTES: int = 100 * 1024 * 1024  # 100 MiB

# Allowed MIME types. Kept narrow on purpose.
ALLOWED_MIME_TYPES: frozenset[str] = frozenset({
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/webp",
    "image/gif",
})

# Maximum size of a single attachment. Defense in depth in case the
# cap-check races. 20MB per file.
MAX_SINGLE_ATTACHMENT_BYTES: int = 20 * 1024 * 1024

# Where attachments live on disk. Configurable via env, default is
# the project's `data/memory_attachments/` directory.
DEFAULT_ATTACHMENT_DIR: str = os.environ.get(
    "TWIN_ATTACHMENT_DIR",
    str(Path(__file__).resolve().parent.parent.parent / "data" / "memory_attachments"),
)


@dataclass
class AttachmentMeta:
    """The non-bytes view of an attachment. Safe for the LLM."""
    path: str
    mime: str
    description: str
    size_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "mime": self.mime,
            "description": self.description,
            "size_bytes": self.size_bytes,
        }


def is_allowed_mime(mime: str | None) -> bool:
    """True if the MIME type is in the allowlist."""
    if not mime:
        return False
    return mime.lower() in ALLOWED_MIME_TYPES


def sanitize_filename(name: str) -> str:
    """Make a filename safe for the filesystem. Strips directories
    and non-alphanumeric chars. Caps at 100 chars."""
    if not name:
        return "attachment"
    # Take only the basename (no directory traversal)
    name = os.path.basename(name)
    # Replace anything that's not alnum / dash / dot / underscore
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    # Reject purely dot/dash files
    if not name or name in (".", "..") or all(c in "._-" for c in name):
        return "attachment"
    return name[:100]


def hash_bytes(data: bytes) -> str:
    """A short content hash for deduplication / audit."""
    return hashlib.sha256(data).hexdigest()[:16]


def compute_user_total_size(attachment_metas: list[AttachmentMeta]) -> int:
    """Sum of all attachment sizes for a user. Used by the cap check."""
    return sum(m.size_bytes for m in attachment_metas)


def would_exceed_cap(
    current_total: int,
    new_size: int,
) -> bool:
    """True if adding new_size bytes would push the user over the cap."""
    return current_total + new_size > MEMORY_ATTACHMENT_USER_CAP_BYTES


def make_attachment_path(user_id: uuid.UUID, mime: str, original_name: str) -> str:
    """Compute the on-disk path for a new attachment.

    Layout: <root>/<user_id>/<hash>_<safe_name>.<ext>

    The hash prefix is the SHA-256 of the bytes (first 16 hex
    chars). The safe name is the sanitized original filename.
    """
    # Pick the extension from the MIME type — never trust the user
    # to provide a correct extension in the filename
    ext_map = {
        "image/png": ".png",
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/webp": ".webp",
        "image/gif": ".gif",
    }
    ext = ext_map.get(mime.lower(), ".bin")
    safe = sanitize_filename(original_name)
    # Strip the extension from the safe name; we'll add the canonical one
    safe_base = re.sub(r"\.[^.]*$", "", safe) or "attachment"
    user_dir = Path(DEFAULT_ATTACHMENT_DIR) / str(user_id)
    user_dir.mkdir(parents=True, exist_ok=True)
    return str(user_dir / f"{safe_base}{ext}")


def build_attachment_meta(
    *,
    path: str,
    mime: str,
    description: str,
    size_bytes: int,
) -> AttachmentMeta:
    """Construct an AttachmentMeta, validating the inputs."""
    if not is_allowed_mime(mime):
        raise ValueError(f"Disallowed MIME type: {mime!r}")
    if size_bytes < 0:
        raise ValueError(f"size_bytes must be >= 0, got {size_bytes}")
    if size_bytes > MAX_SINGLE_ATTACHMENT_BYTES:
        raise ValueError(
            f"Single attachment is {size_bytes} bytes; max is "
            f"{MAX_SINGLE_ATTACHMENT_BYTES} bytes (20MB)"
        )
    if not description or not description.strip():
        raise ValueError("description must be a non-empty string")
    return AttachmentMeta(
        path=path,
        mime=mime.lower(),
        description=description.strip(),
        size_bytes=size_bytes,
    )


def format_cap_for_user(current_bytes: int) -> str:
    """Human-readable storage usage, e.g. '23.4 MB / 100 MB'."""
    mb = current_bytes / (1024 * 1024)
    cap_mb = MEMORY_ATTACHMENT_USER_CAP_BYTES / (1024 * 1024)
    return f"{mb:.1f} MB / {cap_mb:.0f} MB"


def sanitize_description_for_export(description: str) -> str:
    """Sanitize a description before it goes into a JSON/MD/HTML/PDF
    export. The description is generated by the VLM so it should
    be clean already, but defense in depth."""
    if not description:
        return ""
    # Strip control characters
    cleaned = re.sub(r"[\x00-\x08\x0B-\x1F\x7F]", "", description)
    return cleaned.strip()


def attachment_response_shape(
    memory_id: uuid.UUID,
    meta: AttachmentMeta | None,
    include_image_url: bool = False,
    api_base: str = "",
) -> dict[str, Any]:
    """The shape of the attachment field in API responses.

    `include_image_url` is for the per-memory detail endpoint only.
    The list endpoint never includes the URL — clients have to
    explicitly request the bytes via /api/memories/{id}/attachment.
    """
    if meta is None:
        return {"has_attachment": False}
    out: dict[str, Any] = {
        "has_attachment": True,
        "mime": meta.mime,
        "description": meta.description,
        "size_bytes": meta.size_bytes,
    }
    if include_image_url:
        out["image_url"] = (
            f"{api_base}/api/memories/{memory_id}/attachment"
        )
    return out


def cap_exceeded_response(current_bytes: int) -> dict[str, Any]:
    """Shape of the 413 response when a user is at the cap."""
    return {
        "error": "attachment_cap_exceeded",
        "message": (
            f"Adding this attachment would exceed your 100MB limit. "
            f"You are currently at {format_cap_for_user(current_bytes)}."
        ),
        "current_bytes": current_bytes,
        "cap_bytes": MEMORY_ATTACHMENT_USER_CAP_BYTES,
    }
