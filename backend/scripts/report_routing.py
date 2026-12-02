"""Report which model/provider handles each part of the stack."""
from __future__ import annotations

import os

from app.core.config import get_settings


def main() -> None:
    s = get_settings()
    print("=" * 72)
    print("Model routing — what runs where")
    print("=" * 72)
    print(f"CHAT LLM         : ollama  {s.ollama_llm_model}  @ {s.ollama_base_url}")
    print(f"EMBEDDINGS       : ollama  {s.ollama_embed_model}  @ {s.ollama_base_url}")
    print(f"ASR (voice in)   : local faster-whisper '{s.whisper_model}' {s.whisper_device}/{s.whisper_compute_type}")
    print(f"TTS (voice out)  : provider={s.tts_provider}  minimax_model={s.minimax_tts_model}")
    print(f"IMAGE GEN        : IMAGE_GEN_PROVIDER={os.environ.get('IMAGE_GEN_PROVIDER')}")
    print(f"IMAGE UNDERSTAND : local vision model via ollama")

    print()
    print("=" * 72)
    print("Memory wiring")
    print("=" * 72)
    from app.db.models import Memory

    cols = {c.name for c in Memory.__table__.columns}
    for c in ("valid_from", "valid_to", "superseded_by"):
        print(f"memories.{c:16s}: {'present' if c in cols else 'MISSING'}")

    from app.services.memory import MemoryService

    import inspect

    src = inspect.getsource(MemoryService.recall)
    print(f"recall() skips superseded : {'valid_to.is_(None)' in src}")
    src_add = inspect.getsource(MemoryService.add)
    print(f"add() supersedes on re-word: {'supersede' in src_add}")

    try:
        from app.services.memory_dedupe import verify_same_fact

        print(f"dedupe service wired in    : {verify_same_fact is not None}")
    except Exception as exc:  # noqa: BLE001
        print(f"dedupe service wired in    : FAILED {exc}")


if __name__ == "__main__":
    main()
