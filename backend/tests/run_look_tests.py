"""Tiny test runner for pure-logic tests in this sandbox.

Why this exists: the sandbox doesn't have pytest, structlog, or sqlalchemy
installed. The look service imports sqlalchemy at the top of the module,
so a direct `import app.services.look` fails. But the *pure-logic*
parts of the module (the option lists, the constants, the dataclasses,
the prompt-building method) can be tested by extracting the test bodies
and running them against a hand-built fake module.

This runner reads test_look_service.py, evaluates each test_* function
in a sandbox that has the look service's pure-logic surface pre-loaded,
and reports pass/fail.

For real CI on the user's local machine, pytest with the real backend
deps is the right path. See tests/conftest.py for that.
"""
from __future__ import annotations

import importlib.util
import sys
import traceback
from pathlib import Path


def _load_look_pure_logic():
    """Extract the pure-logic surface from look.py without importing
    the full module (which needs sqlalchemy).

    We do this by reading the source and exec'ing just the constants
    and dataclasses we need. The cleaner fix is to refactor look.py
    to split pure-logic out of DB-bound code, but that's a separate
    refactor PR; for now, this runner unblocks verification.
    """
    look_path = Path(__file__).resolve().parent.parent / "app" / "services" / "look.py"
    src = look_path.read_text()

    # Build a fake module with the things we need.
    fake = {}
    # Run only the parts that don't import sqlalchemy. Specifically,
    # we extract the module-level constants and dataclasses by exec'ing
    # the source with sqlalchemy stubbed.
    import types
    sqlalchemy_stub = types.ModuleType("sqlalchemy")
    sqlalchemy_stub.and_ = lambda *a, **k: None
    sqlalchemy_stub.func = types.SimpleNamespace(count=lambda *a, **k: None)
    sqlalchemy_stub.select = lambda *a, **k: None
    sqlalchemy_stub.update = lambda *a, **k: None
    sys.modules["sqlalchemy"] = sqlalchemy_stub

    # Stub the sqlalchemy.ext.asyncio submodule for the AsyncSession import
    sqla_ext_async = types.ModuleType("sqlalchemy.ext.asyncio")
    class _AsyncSessionStub:
        pass
    sqla_ext_async.AsyncSession = _AsyncSessionStub
    sys.modules["sqlalchemy.ext.asyncio"] = sqla_ext_async

    # Stub the app.* dependencies too
    for mod_name in [
        "app", "app.core", "app.core.config", "app.db", "app.db.models",
        "app.services", "app.services.image_gen",
        "sqlalchemy", "sqlalchemy.ext", "sqlalchemy.ext.asyncio",
    ]:
        sys.modules.setdefault(mod_name, types.ModuleType(mod_name))

    # Patch the get_settings import
    config_stub = sys.modules["app.core.config"]
    config_stub.get_settings = lambda: types.SimpleNamespace(
        look_storage_dir="./data/twin_looks",
        minimax_api_key="",  # unused in pure-logic tests
    )

    models_stub = sys.modules["app.db.models"]
    # Just enough to satisfy the type annotations (annotations are strings)
    class _StubTwin:
        pass
    class _StubUser:
        pass
    class _StubTwinLookAsset:
        pass
    models_stub.Twin = _StubTwin
    models_stub.User = _StubUser
    models_stub.TwinLookAsset = _StubTwinLookAsset

    image_gen_stub = sys.modules["app.services.image_gen"]
    class _StubImageGenService:
        pass
    class _StubGeneratedImage:
        pass
    image_gen_stub.ImageGenService = _StubImageGenService
    image_gen_stub.GeneratedImage = _StubGeneratedImage
    image_gen_stub.get_image_gen_service = lambda: _StubImageGenService()

    # Now exec the look.py source
    exec(compile(src, str(look_path), "exec"), fake)
    return fake


def main() -> int:
    test_path = Path(__file__).resolve().parent / "test_look_service.py"
    fake = _load_look_pure_logic()

    # The test file imports `app.services.look`. We make the fake
    # module available under that name.
    look_mod = type(sys)("app.services.look")
    look_mod.__dict__.update({
        k: v for k, v in fake.items()
        if not k.startswith("__")
    })
    sys.modules["app.services.look"] = look_mod

    # Load and run the tests
    spec = importlib.util.spec_from_file_location("test_look_service", test_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    passed = 0
    failed = 0
    failures = []
    for name in dir(mod):
        if not name.startswith("test_"):
            continue
        fn = getattr(mod, name)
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
        print()
        print("  Failure details:")
        for name, tb in failures:
            print(f"  --- {name} ---")
            print(tb)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
