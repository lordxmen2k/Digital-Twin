"""v5.3 test runner — the full v5.3 test suite in one shot.

This is the canonical entry point for the v5.3 release. It
loads all v5.3 test files (backup + pg_oauth_state + caches)
in dependency order and runs them.

For the full project test suite (v4.x + v5.x), use run_all.sh.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


# Add backend to path
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))


def _load_test(name: str, path: Path) -> unittest.TestCase:
    """Load a test module by file path."""
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# v5.3 tests (in dependency order)
TEST_FILES = [
    "tests.test_backup",
    "tests.test_pg_oauth_state",
    "tests.test_caches",
]


def main() -> int:
    """Run the v5.3 test suite. Returns 0 on success, 1 on failure."""
    suite = unittest.TestSuite()
    for test_path in TEST_FILES:
        module_name = test_path.replace(".", "/")
        path = backend_dir / f"{module_name}.py"
        if not path.exists():
            print(f"  SKIP {test_path} (not found: {path})")
            continue
        mod = _load_test(test_path, path)
        suite.addTests(unittest.TestLoader().loadTestsFromModule(mod))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
