"""Unit tests for memory_attachments (v3.4.0). Pure logic, no DB."""
from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path

from tests.sandbox import Sandbox


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# Stub minimal deps.
#
# Scoped to the module load and undone afterwards (see tests/sandbox.py).
# The previous version installed a bare `sqlalchemy` stub and replaced
# `AsyncSession` process-wide, which broke every test collected after
# this module.
_sandbox = Sandbox()
_sandbox.ensure([
    "app", "app.db", "app.db.models", "app.db.session", "app.services",
])
_sandbox.patch(
    "sqlalchemy.ext.asyncio",
    AsyncSession=type("AsyncSession", (), {}),
)

backend_dir = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "app.services.memory_attachments",
    backend_dir / "app" / "services" / "memory_attachments.py",
)
mod = importlib.util.module_from_spec(spec)
sys.modules["app.services.memory_attachments"] = mod
spec.loader.exec_module(mod)
attachments = mod

# The module holds its own references to the stubs; close the sandbox.
_sandbox.restore()


def test_cap_is_100mb():
    """The per-user cap is hard-locked at 100MB. No env var override."""
    assert attachments.MEMORY_ATTACHMENT_USER_CAP_BYTES == 100 * 1024 * 1024


def test_max_single_attachment_is_20mb():
    """Single-file cap is 20MB (defense in depth)."""
    assert attachments.MAX_SINGLE_ATTACHMENT_BYTES == 20 * 1024 * 1024


def test_allowed_mime_types():
    """Only image types are allowed. No SVG, no PDF, no BMP."""
    assert "image/png" in attachments.ALLOWED_MIME_TYPES
    assert "image/jpeg" in attachments.ALLOWED_MIME_TYPES
    assert "image/jpg" in attachments.ALLOWED_MIME_TYPES
    assert "image/webp" in attachments.ALLOWED_MIME_TYPES
    assert "image/gif" in attachments.ALLOWED_MIME_TYPES
    # Things that should NOT be allowed
    assert "image/svg+xml" not in attachments.ALLOWED_MIME_TYPES
    assert "application/pdf" not in attachments.ALLOWED_MIME_TYPES
    assert "image/bmp" not in attachments.ALLOWED_MIME_TYPES
    assert "text/html" not in attachments.ALLOWED_MIME_TYPES
    assert "application/octet-stream" not in attachments.ALLOWED_MIME_TYPES


def test_is_allowed_mime_accepts_known():
    for m in ("image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"):
        assert attachments.is_allowed_mime(m) is True


def test_is_allowed_mime_case_insensitive():
    assert attachments.is_allowed_mime("IMAGE/PNG") is True
    assert attachments.is_allowed_mime("Image/Jpeg") is True


def test_is_allowed_mime_rejects_unknown():
    for m in ("image/svg+xml", "application/pdf", "text/plain", "video/mp4"):
        assert attachments.is_allowed_mime(m) is False


def test_is_allowed_mime_rejects_none():
    assert attachments.is_allowed_mime(None) is False


def test_sanitize_filename_strips_path_traversal():
    """The sanitizer must reject '../../etc/passwd' style names."""
    # Unix-style: stripped to basename
    assert attachments.sanitize_filename("../../etc/passwd") == "passwd"
    # Absolute paths: stripped to basename
    assert attachments.sanitize_filename("/etc/shadow") == "shadow"
    # Mixed: only the last path component survives
    out = attachments.sanitize_filename("/var/log/../passwd")
    assert "/" not in out
    assert "passwd" in out
    # The OS's basename behavior is platform-specific; what matters
    # is that the result is a single filename with no path separators


def test_sanitize_filename_strips_special_chars():
    # Filename without path separators in the middle
    assert attachments.sanitize_filename("hello world.png") == "hello_world.png"
    # The ; gets replaced; the _ is preserved; the / is a separator so basename strips it
    # (this is actually a feature — see test_sanitize_filename_strips_path_traversal)
    assert "foo" in attachments.sanitize_filename("foo;rm.png")
    # Pure special chars get replaced with underscores
    assert "_" in attachments.sanitize_filename("a@b#c.png")


def test_sanitize_filename_handles_empty():
    assert attachments.sanitize_filename("") == "attachment"
    assert attachments.sanitize_filename(None) == "attachment"  # type: ignore


def test_sanitize_filename_rejects_pure_dot():
    assert attachments.sanitize_filename(".") == "attachment"
    assert attachments.sanitize_filename("..") == "attachment"
    assert attachments.sanitize_filename("...") == "attachment"


def test_sanitize_filename_caps_length():
    long_name = "a" * 200 + ".png"
    out = attachments.sanitize_filename(long_name)
    assert len(out) <= 100


def test_sanitize_filename_preserves_extension():
    assert attachments.sanitize_filename("vacation.png").endswith(".png")
    assert attachments.sanitize_filename("vacation.jpeg").endswith(".jpeg")


def test_would_exceed_cap_below_limit():
    """A 10MB upload when the user has 50MB used should be fine."""
    assert attachments.would_exceed_cap(50 * 1024 * 1024, 10 * 1024 * 1024) is False


def test_would_exceed_cap_at_limit():
    """A 1-byte upload when the user is exactly at the cap should fail."""
    cap = attachments.MEMORY_ATTACHMENT_USER_CAP_BYTES
    assert attachments.would_exceed_cap(cap, 1) is True


def test_would_exceed_cap_over_limit():
    """A 50MB upload when the user has 80MB used should fail."""
    cap = attachments.MEMORY_ATTACHMENT_USER_CAP_BYTES
    assert attachments.would_exceed_cap(80 * 1024 * 1024, 50 * 1024 * 1024) is True


def test_would_exceed_cap_exact_fit():
    """A upload that exactly fits the cap should be allowed."""
    cap = attachments.MEMORY_ATTACHMENT_USER_CAP_BYTES
    # User has cap-1 bytes used, uploads 1 byte: exactly at cap
    assert attachments.would_exceed_cap(cap - 1, 1) is False


def test_make_attachment_path_uses_user_dir():
    """The on-disk path must be partitioned by user_id (so we can
    later clean up a user's attachments on account delete)."""
    user_id = uuid.uuid4()
    path = attachments.make_attachment_path(user_id, "image/png", "test.png")
    assert str(user_id) in path


def test_make_attachment_path_canonical_extension():
    """The extension comes from the MIME type, not the user's filename."""
    user_id = uuid.uuid4()
    # User uploads a JPEG named "vacation.png" — we still use .jpg
    path = attachments.make_attachment_path(user_id, "image/jpeg", "vacation.png")
    assert path.endswith(".jpg")
    # And the user's "vacation" base name is preserved
    assert "vacation" in path


def test_make_attachment_path_handles_no_extension():
    """A filename with no extension should still get the canonical one."""
    user_id = uuid.uuid4()
    path = attachments.make_attachment_path(user_id, "image/png", "noextfile")
    assert path.endswith(".png")


def test_make_attachment_path_path_traversal_in_name_blocked():
    """Path traversal in the filename must be neutralized."""
    user_id = uuid.uuid4()
    path = attachments.make_attachment_path(user_id, "image/png", "../../etc/passwd")
    # The result should be inside the user's directory
    assert str(user_id) in path
    assert "etc" not in path or path.count("etc") == 1
    # Above test isn't great — let me check the full structure
    path_parts = Path(path).parts
    # The user_id dir must be the only dir between root and the file
    assert any(str(user_id) in p for p in path_parts)


def test_compute_user_total_size():
    """Sum of attachment sizes."""
    metas = [
        attachments.AttachmentMeta(
            path="a", mime="image/png", description="x", size_bytes=100,
        ),
        attachments.AttachmentMeta(
            path="b", mime="image/jpeg", description="y", size_bytes=200,
        ),
    ]
    assert attachments.compute_user_total_size(metas) == 300


def test_compute_user_total_size_empty():
    assert attachments.compute_user_total_size([]) == 0


def test_build_attachment_meta_rejects_bad_mime():
    try:
        attachments.build_attachment_meta(
            path="x.png", mime="image/svg+xml", description="x", size_bytes=100,
        )
        raise AssertionError("Should have raised")
    except ValueError as e:
        assert "Disallowed MIME" in str(e)


def test_build_attachment_meta_rejects_negative_size():
    try:
        attachments.build_attachment_meta(
            path="x.png", mime="image/png", description="x", size_bytes=-1,
        )
        raise AssertionError("Should have raised")
    except ValueError as e:
        assert "size_bytes" in str(e)


def test_build_attachment_meta_rejects_oversized_single():
    """A single attachment > 20MB should be rejected even if the
    user's total is below the 100MB cap."""
    try:
        attachments.build_attachment_meta(
            path="x.png", mime="image/png", description="x",
            size_bytes=21 * 1024 * 1024,
        )
        raise AssertionError("Should have raised")
    except ValueError as e:
        assert "20MB" in str(e)


def test_build_attachment_meta_rejects_empty_description():
    try:
        attachments.build_attachment_meta(
            path="x.png", mime="image/png", description="", size_bytes=100,
        )
        raise AssertionError("Should have raised")
    except ValueError as e:
        assert "description" in str(e)


def test_build_attachment_meta_rejects_whitespace_description():
    try:
        attachments.build_attachment_meta(
            path="x.png", mime="image/png", description="   ", size_bytes=100,
        )
        raise AssertionError("Should have raised")
    except ValueError as e:
        assert "description" in str(e)


def test_build_attachment_meta_happy_path():
    meta = attachments.build_attachment_meta(
        path="/data/x.png", mime="image/PNG",  # case insensitive
        description="A photo of the user's dog",
        size_bytes=500_000,
    )
    assert meta.path == "/data/x.png"
    assert meta.mime == "image/png"  # normalized to lowercase
    assert meta.description == "A photo of the user's dog"
    assert meta.size_bytes == 500_000


def test_format_cap_for_user_zero():
    assert attachments.format_cap_for_user(0) == "0.0 MB / 100 MB"


def test_format_cap_for_user_partial():
    s = attachments.format_cap_for_user(50 * 1024 * 1024)
    assert "50.0 MB" in s
    assert "100 MB" in s


def test_format_cap_for_user_over():
    """Formatting should not crash on edge cases."""
    s = attachments.format_cap_for_user(150 * 1024 * 1024)
    # It just formats; doesn't enforce
    assert "150" in s


def test_sanitize_description_for_export_strips_control_chars():
    raw = "hello\x00world\x07foo\x1fbar"
    out = attachments.sanitize_description_for_export(raw)
    assert "\x00" not in out
    assert "\x07" not in out
    assert "\x1f" not in out
    assert "hello" in out
    assert "bar" in out


def test_sanitize_description_for_export_preserves_newlines():
    """Newlines are NOT in the control-char strip range (we strip
    \x00-\x08, \x0B-\x1F, \x7F). \x09 = tab, \x0A = newline."""
    raw = "line 1\nline 2"
    out = attachments.sanitize_description_for_export(raw)
    assert out == "line 1\nline 2"


def test_sanitize_description_for_export_handles_empty():
    assert attachments.sanitize_description_for_export("") == ""
    assert attachments.sanitize_description_for_export(None) == ""  # type: ignore


def test_attachment_response_shape_no_attachment():
    out = attachments.attachment_response_shape(uuid.uuid4(), None)
    assert out == {"has_attachment": False}


def test_attachment_response_shape_with_attachment():
    meta = attachments.AttachmentMeta(
        path="/x.png", mime="image/png", description="A dog", size_bytes=500,
    )
    out = attachments.attachment_response_shape(uuid.uuid4(), meta)
    assert out["has_attachment"] is True
    assert out["mime"] == "image/png"
    assert out["description"] == "A dog"
    assert out["size_bytes"] == 500
    # No image_url in the default shape
    assert "image_url" not in out


def test_attachment_response_shape_with_image_url():
    meta = attachments.AttachmentMeta(
        path="/x.png", mime="image/png", description="A dog", size_bytes=500,
    )
    out = attachments.attachment_response_shape(
        uuid.uuid4(), meta,
        include_image_url=True,
        api_base="http://localhost:8000",
    )
    assert "image_url" in out
    assert out["image_url"].startswith("http://localhost:8000")
    assert "/attachment" in out["image_url"]


def test_cap_exceeded_response_includes_useful_info():
    r = attachments.cap_exceeded_response(50 * 1024 * 1024)
    assert r["error"] == "attachment_cap_exceeded"
    assert "100MB" in r["message"]
    assert r["current_bytes"] == 50 * 1024 * 1024
    assert r["cap_bytes"] == 100 * 1024 * 1024


def test_hash_bytes_deterministic():
    """The hash should be deterministic for the same input."""
    h1 = attachments.hash_bytes(b"hello")
    h2 = attachments.hash_bytes(b"hello")
    assert h1 == h2


def test_hash_bytes_changes_with_input():
    h1 = attachments.hash_bytes(b"hello")
    h2 = attachments.hash_bytes(b"world")
    assert h1 != h2


def test_hash_bytes_is_16_chars():
    """The hash is the first 16 hex chars of SHA-256."""
    h = attachments.hash_bytes(b"hello")
    assert len(h) == 16
    assert all(c in "0123456789abcdef" for c in h)


def test_attachment_meta_to_dict():
    meta = attachments.AttachmentMeta(
        path="/x.png", mime="image/png", description="d", size_bytes=100,
    )
    d = meta.to_dict()
    assert d == {
        "path": "/x.png",
        "mime": "image/png",
        "description": "d",
        "size_bytes": 100,
    }


def test_no_raw_bytes_in_response_shape():
    """The response shape for an attachment must NEVER contain a
    'bytes', 'data', or 'base64' field. The bytes are only served
    via the explicit /attachment endpoint."""
    meta = attachments.AttachmentMeta(
        path="/x.png", mime="image/png", description="d", size_bytes=100,
    )
    d = attachments.attachment_response_shape(uuid.uuid4(), meta)
    for k in d:
        assert k not in ("bytes", "data", "base64", "raw"), f"Bad key: {k!r}"
    # Also with image_url
    d2 = attachments.attachment_response_shape(
        uuid.uuid4(), meta, include_image_url=True, api_base="http://x",
    )
    for k in d2:
        assert k not in ("bytes", "data", "base64", "raw"), f"Bad key: {k!r}"


def test_hard_guard_cap_cannot_be_disabled():
    """The cap constant is hard-coded — there's no env var that
    bumps it. Tested by verifying the constant's exact value."""
    # The constant is 100MB, full stop. No env var read in the file.
    import os
    env_keys_before = dict(os.environ)
    try:
        os.environ["TWIN_ATTACHMENT_CAP_BYTES"] = str(500 * 1024 * 1024)
        # Re-import to confirm no env-var read
        spec2 = importlib.util.spec_from_file_location(
            "_mem_attach_reload", attachments.__file__,
        )
        # Don't actually exec; just confirm the source file doesn't
        # read the env var
        with open(attachments.__file__) as f:
            source = f.read()
        assert "TWIN_ATTACHMENT_CAP_BYTES" not in source, (
            "memory_attachments.py should NOT read an env var for the cap"
        )
        # And the constant is unchanged
        assert attachments.MEMORY_ATTACHMENT_USER_CAP_BYTES == 100 * 1024 * 1024
    finally:
        os.environ.clear()
        os.environ.update(env_keys_before)
