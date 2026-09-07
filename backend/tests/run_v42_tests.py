"""Run all v4.2.0 unit tests.

Each test file is a standalone unittest module. The PYTHONPATH must
include `backend/` so the `app.*` imports resolve. This runner sets
that up and runs all 7 v4.2.0 test files.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

# Make `app.*` importable
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))


def main() -> int:
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    test_files = [
        "test_task_runner",
        "test_proactive_flow",
        "test_skill_evaluator",
        "test_scheduler_tasks",
        "test_v42_background",
        "test_body_schema",
        "test_skill_evaluator_integration",
    ]
    for name in test_files:
        mod = __import__(f"tests.{name}")
        suite.addTests(loader.loadTestsFromName(f"tests.{name}"))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
