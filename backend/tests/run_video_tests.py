"""Pure-Python runner for test_video_service.py (no pytest in sandbox).

Same approach as run_look_tests.py: stub the app.* and sqlalchemy
imports so the video module can be loaded without its DB deps, then
run the pure-logic test functions.
"""
from __future__ import annotations

import importlib.util
import sys
import traceback
from pathlib import Path


def _load_video_pure_logic():
    import types
    # Stub the app.* and sqlalchemy deps that video.py imports
    for mod_name in [
        "app", "app.core", "app.core.config", "app.db", "app.db.models",
        "app.services", "app.services.image_gen", "app.services.voice_out",
        "app.services.look", "app.services.llm",
        "sqlalchemy", "sqlalchemy.ext", "sqlalchemy.ext.asyncio",
    ]:
        sys.modules.setdefault(mod_name, types.ModuleType(mod_name))

    # Stub the symbols video.py imports
    config_stub = sys.modules["app.core.config"]
    config_stub.get_settings = lambda: types.SimpleNamespace(
        video_storage_dir="./data/twin_videos",
        video_narration_dir="./data/twin_videos/narration",
        video_music_path=None,
    )

    models_stub = sys.modules["app.db.models"]
    class _StubUser:
        pass
    class _StubTwin:
        pass
    class _StubTwinVideo:
        pass
    class _StubGeneratedImage:
        pass
    models_stub.User = _StubUser
    models_stub.Twin = _StubTwin
    models_stub.TwinVideo = _StubTwinVideo
    models_stub.GeneratedImage = _StubGeneratedImage

    image_gen_stub = sys.modules["app.services.image_gen"]
    class _StubImageGenService:
        pass
    class _StubGeneratedImage2:
        pass
    image_gen_stub.ImageGenService = _StubImageGenService
    image_gen_stub.GeneratedImage = _StubGeneratedImage2
    image_gen_stub.get_image_gen_service = lambda: _StubImageGenService()

    voice_out_stub = sys.modules["app.services.voice_out"]
    class _StubTTSService:
        pass
    voice_out_stub.TTSService = _StubTTSService

    look_stub = sys.modules["app.services.look"]
    class _StubLookService:
        pass
    look_stub.LookService = _StubLookService
    look_stub.get_look_service = lambda: _StubLookService()

    llm_stub = sys.modules["app.services.llm"]
    class _StubOllamaClient:
        pass
    llm_stub.OllamaClient = _StubOllamaClient

    sqlalchemy_stub = sys.modules["sqlalchemy"]
    sqlalchemy_stub.select = lambda *a, **k: None
    sqlalchemy_stub.and_ = lambda *a, **k: None
    sqlalchemy_stub.func = types.SimpleNamespace(count=lambda *a, **k: None)
    sqlalchemy_stub.update = lambda *a, **k: None
    sys.modules["sqlalchemy.ext.asyncio"].AsyncSession = type("AsyncSession", (), {})

    # Now exec video.py
    video_path = Path(__file__).resolve().parent.parent / "app" / "services" / "video.py"
    src = video_path.read_text()
    fake = {}
    exec(compile(src, str(video_path), "exec"), fake)
    return fake


def main() -> int:
    test_path = Path(__file__).resolve().parent / "test_video_service.py"
    fake = _load_video_pure_logic()

    video_mod = type(sys)("app.services.video")
    video_mod.__dict__.update({k: v for k, v in fake.items() if not k.startswith("__")})
    sys.modules["app.services.video"] = video_mod

    spec = importlib.util.spec_from_file_location("test_video_service", test_path)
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
