"""Run v4.7.0 tests (credentials vault + integrations + skills)."""
import sys
import unittest
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))


def main() -> int:
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for name in (
        "test_credentials_vault",
        "test_integrations_registry",
        "test_integration_skills",
    ):
        suite.addTests(loader.loadTestsFromName(f"tests.{name}"))
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
