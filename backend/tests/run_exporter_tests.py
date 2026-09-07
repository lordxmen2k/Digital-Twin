"""Pure-Python runner for test_exporter.py (no pytest in sandbox)."""
from __future__ import annotations

import importlib.util
import sys
import traceback
from pathlib import Path


def main() -> int:
    test_path = Path(__file__).resolve().parent / "test_exporter.py"

    # Load the exporter module directly. Register it in sys.modules
    # BEFORE exec_module so the @dataclass decorator can find it.
    exporter_path = Path(__file__).resolve().parent.parent / "app" / "services" / "exporter.py"
    spec = importlib.util.spec_from_file_location("app.services.exporter", exporter_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["app.services.exporter"] = mod
    spec.loader.exec_module(mod)

    # Run the tests
    spec_t = importlib.util.spec_from_file_location("test_exporter", test_path)
    test_mod = importlib.util.module_from_spec(spec_t)
    spec_t.loader.exec_module(test_mod)

    passed = 0
    failed = 0
    failures = []
    for name in dir(test_mod):
        if not name.startswith("test_"):
            continue
        fn = getattr(test_mod, name)
        try:
            fn()
            print(f"  PASS  {name}")
            passed += 1
        except Exception as e:
            tb = traceback.format_exc()
            print(f"  FAIL  {name}")
            print(f"    {tb.splitlines()[-1]}")
            failures.append((name, tb))
            failed += 1

    print()
    print(f"  {passed} passed, {failed} failed, {passed + failed} total")
    if failures:
        for name, tb in failures:
            print(f"  --- {name} ---")
            print(tb)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
