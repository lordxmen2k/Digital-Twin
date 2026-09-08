"""v5.4 test runner.

For the full project test suite (v4.x + v5.x), use run_all.sh.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))


TEST_FILES = [
    "tests.test_shared_cache",
    "tests.test_oauth_registration",
    "tests.test_v54_settings",
]


def main() -> int:
    suite = unittest.TestSuite()
    for test_path in TEST_FILES:
        module_name = test_path.replace(".", "/")
        path = backend_dir / f"{module_name}.py"
        if not path.exists():
            print(f"  SKIP {test_path} (not found: {path})")
            continue
        spec = importlib.util.spec_from_file_location(test_path, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[test_path] = mod
        spec.loader.exec_module(mod)
        suite.addTests(unittest.TestLoader().loadTestsFromModule(mod))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
