"""Pure-Python runner for the v4.1.0 skills foundation tests.

Runs all 5 test files in order:
- test_skill_loader.py
- test_skill_dispatcher.py
- test_skill_runner.py
- test_refusals_v2.py
- test_skill_integration.py
"""
from __future__ import annotations

import importlib.util
import logging
import sys
import traceback
from pathlib import Path


def _run_one(test_path: Path) -> tuple[int, int]:
    """Run all test_* functions in the given file. Returns (passed, failed)."""
    spec = importlib.util.spec_from_file_location(test_path.stem, test_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    passed = 0
    failed = 0
    for name in dir(mod):
        if not name.startswith("test_"):
            continue
        try:
            getattr(mod, name)()
            passed += 1
        except Exception as e:
            tb = traceback.format_exc()
            print(f"  FAIL  {name}")
            print(f"    {tb.splitlines()[-1]}")
            failed += 1
    return passed, failed


def main() -> int:
    # Silence the noisy logger from the runner's exception path
    logging.disable(logging.CRITICAL)

    tests_dir = Path(__file__).resolve().parent
    files = [
        "test_skill_loader.py",
        "test_skill_dispatcher.py",
        "test_skill_runner.py",
        "test_refusals_v2.py",
        "test_skill_integration.py",
    ]

    total_pass = 0
    total_fail = 0
    for fname in files:
        print(f"\n=== {fname} ===")
        p, f = _run_one(tests_dir / fname)
        total_pass += p
        total_fail += f
        print(f"  {p} passed, {f} failed")

    print()
    print(f"  TOTAL: {total_pass} passed, {total_fail} failed, "
          f"{total_pass + total_fail} tests")
    return 0 if total_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
