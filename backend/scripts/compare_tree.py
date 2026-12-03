"""Compare the container's backend tree against a git-archive of HEAD.

The archive is produced on Windows, where git applies the eol conversion, so
every file differs by CRLF vs LF. Normalise both sides before comparing --
the question is whether the running container executes the committed code,
not which line endings the checkout used.

    docker cp .git/head_backend.tar twin-backend:/tmp/head_backend.tar
    docker cp scripts/compare_tree.py twin-backend:/tmp/compare_tree.py
    docker exec twin-backend python3 /tmp/compare_tree.py
"""
from __future__ import annotations

import hashlib
import os
import sys

LEFT = "/tmp/headcheck/backend"
RIGHT = "/app/backend"
SKIP_DIRS = {"__pycache__", ".cache", ".pytest_cache", "data", "node_modules", ".git"}
SKIP_FILES = {".DS_Store"}


def norm(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read().replace(b"\r\n", b"\n")


def digest(path: str) -> str:
    return hashlib.sha256(norm(path)).hexdigest()


def walk(root: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if name in SKIP_FILES or name.endswith((".pyc", ".pyo")):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            try:
                out[rel] = digest(full)
            except OSError:
                continue
    return out


def main() -> int:
    left = walk(LEFT)
    right = walk(RIGHT)

    only_left = sorted(set(left) - set(right))
    only_right = sorted(set(right) - set(left))
    changed = sorted(k for k in set(left) & set(right) if left[k] != right[k])

    print(f"files compared: {len(set(left) & set(right))}")
    if only_left:
        print(f"\nONLY IN HEAD ({len(only_left)}):")
        for k in only_left[:40]:
            print(f"  {k}")
    if only_right:
        print(f"\nONLY IN CONTAINER ({len(only_right)}):")
        for k in only_right[:40]:
            print(f"  {k}")
    if changed:
        print(f"\nCONTENT DIFFERS ({len(changed)}):")
        for k in changed[:40]:
            print(f"  {k}")
    if not (only_left or only_right or changed):
        print("\nRESULT: the container's backend matches HEAD exactly.")
        return 0
    print("\nRESULT: DIFFERENCES FOUND (see above)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
