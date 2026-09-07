"""Run v5.0 tests (user_stated_facts + 5 new reservoir entries)."""
import sys
import unittest
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))


def main() -> int:
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for name in (
        "test_user_stated_facts",
        "test_v50_entries",
    ):
        suite.addTests(loader.loadTestsFromName(f"tests.{name}"))
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
