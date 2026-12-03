"""Application configuration loaded from environment variables."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration. Reads from .env or environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # App
    app_name: str = "Digital Twin"
    app_env: Literal["dev", "staging", "prod"] = "dev"
    debug: bool = True
    log_level: str = "INFO"

    # Server
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_base_url: str = "http://localhost:8000"  # Used for webhooks
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # Database
    database_url: str = "postgresql+asyncpg://twin:twin@localhost:5432/twin"
    database_url_sync: str = "postgresql+psycopg://twin:twin@localhost:5432/twin"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Auth
    jwt_secret: str = "CHANGE_ME_TO_A_RANDOM_64_CHAR_STRING"
    jwt_algorithm: str = "HS256"
    jwt_expire_days: int = 30

    # Telegram
    telegram_bot_token: str = ""  # Get from @BotFather
    telegram_bot_username: str = ""  # e.g. "MyTwinBot"
    telegram_webhook_url: str = ""  # e.g. "https://api.example.com/telegram/webhook"
    telegram_use_webhook: bool = False  # False = polling (easier for dev)
    # Master switch for starting the bot at all. Set to false to skip bot
    # startup (e.g., when the token is already in use by another deployed
    # instance — running both will cause Telegram to reject the second poller).
    # The web UI / API / DB keep working; only Telegram chat is unavailable.
    telegram_bot_enabled: bool = True

    # Ollama (local LLM + embeddings)
    ollama_base_url: str = "http://localhost:11434"
    # The role-play model. Rocinante-X-12B (Apache 2.0) is a Nemo-12B
    # fine-tune built for role-play. It is a GGUF on the host, bind-mounted
    # read-only into the Ollama container and imported once -- see
    # backend/models/rocinnante.Modelfile.
    ollama_llm_model: str = "rocinnante"
    # The utility model: memory extraction, memory dedupe, memory
    # consolidation, persona generation and image-prompt rewriting.
    #
    # It defaults to the SAME model as the chat path, and that is not
    # laziness -- it is measured. The role-play model occupies ~9.6 GiB
    # of VRAM and a 7B model needs 4.3 GiB, so they cannot share the
    # 12 GB card: every call evicts the other. Measured cost of running
    # them separately: an alternating turn takes 6.96s and then 14.87s,
    # almost all of it model load overhead (scripts/probe_model_coexistence.py).
    #
    # Pointing this at a different model is still supported, but it
    # reintroduces that swap. Do it only if you are willing to pay it.
    ollama_utility_model: str = "rocinnante"
    ollama_embed_model: str = "bge-large"
    # Fallback context window, used only if Ollama cannot be asked for
    # the model's real num_ctx. The live value is read from Ollama's own
    # metadata (see OllamaClient.context_length), so this only has to be
    # right when Ollama is unreachable.
    ollama_context_tokens: int = 8192
    # Generous, because the first request to a cold role-play model pays
    # the model load (several seconds) on top of the generation.
    ollama_timeout: int = 180

    # Chat mode — "persona" (default, uses persona_prompt + memory +
    # search context) or "raw" (bypasses all of that, just current
    # conversation history goes to the model — like `ollama run`).
    chat_mode: Literal["persona", "raw"] = "persona"

    # Whisper (local ASR)
    # Whisper STT model. Options (small → large):
    #   tiny    - 75MB,  fastest,   ~30% WER
    #   base    - 150MB, fast,      ~20% WER
    #   small   - 500MB, medium,    ~15% WER
    #   medium  - 1.5GB, slow,      ~10% WER
    #   large-v3- 3GB,   slowest,   ~7% WER (best quality)
    # Default: base — good quality/speed balance for dev.
    # Override with WHISPER_MODEL=large-v3 in production.
    whisper_model: str = "base"
    whisper_device: str = "cpu"  # "cpu" or "cuda"
    whisper_compute_type: str = "int8"  # "int8", "float16", "float32"
    whisper_cache_dir: Path = Path("./.cache/whisper")
    # Timeout (seconds) for first-time model download from HuggingFace.
    # Subsequent loads are instant from local cache.
    whisper_download_timeout_s: int = 300

    # SearXNG (local web search)
    searxng_url: str = "http://localhost:8888"
    searxng_timeout: int = 10

    # MiniMax TTS (only external API)
    # Get MINIMAX_API_KEY from https://platform.minimax.io → API Keys
    # Get MINIMAX_GROUP_ID from the same dashboard (project-level identifier)
    minimax_api_key: str = ""  # Bearer token
    minimax_group_id: str = ""  # Project Group ID
    minimax_t2a_url: str = "https://api.minimax.io/v1/t2a_v2"  # Use api.minimaxi.chat for mainland China
    minimax_tts_model: str = "speech-2.8-turbo"  # current turbo tier
    # The "hd" tier is described by MiniMax as "ultra-realistic quality
    # featuring sound tags". Slower and dearer than turbo, so turbo stays
    # the default; set this in .env to switch.
    minimax_tts_model_hd: str = "speech-2.8-hd"
    # "quality" runs a hybrid LLM + rule-based normalizer and noticeably
    # improves how numbers and abbreviations are read. Non-streaming
    # requests on speech-2.6/2.8 honour it; older models fall back to
    # "basic" without an error.
    minimax_text_normalization_mode: str = "quality"
    # How long to stop calling MiniMax after the account reports it cannot
    # pay (error 1008/2053/2057/2067). While the breaker is open the bot
    # goes straight to the local Kokoro voice instead of firing doomed
    # requests on every message. It re-probes automatically afterwards, so
    # topping up the account needs no config change.
    minimax_balance_cooldown_seconds: int = 300
    minimax_tts_default_voice: str = "English_Upbeat_Woman"
    minimax_f0_target_hz_male: float = 130.0
    minimax_f0_target_hz_female: float = 200.0
    minimax_f0_tolerance_hz: float = 15.0
    minimax_tts_cache_dir: Path = Path("./.cache/tts")

    # ── MiniMax image generation (v1.1+) ──
    # Image generation endpoint. Same key as TTS.
    minimax_image_gen_url: str = "https://api.minimax.io/v1/image_generation"
    minimax_image_model: str = "image-01"  # The only MiniMax image model currently
    minimax_image_storage_dir: Path = Path("./data/generated_images")
    # Maximum image generations per user per day (anti-spam)
    image_gen_daily_limit: int = 20
    # Maximum image understanding calls per user per day (vision is cheap, no real limit needed)
    image_understand_daily_limit: int = 100

    # ── MiniMax image understanding / vision (v1.1+) ──
    minimax_vlm_url: str = "https://api.minimax.io/v1/coding_plan/vlm"
    minimax_vlm_model: str = "MiniMax-VL-01"  # Or "MiniMax-M3" for M3 series

    # ── TTS provider selection ──
    # Which TTS backend to use. Options:
    #   minimax - MiniMax cloud TTS (best quality, requires MINIMAX_API_KEY)
    #   kokoro  - Local Kokoro-82M TTS (offline, free, far more expressive)
    #   auto    - Try MiniMax first, fall back to Kokoro if unavailable
    # "piper" is accepted as a legacy alias for "kokoro" so an old .env
    # does not break, but Piper itself is no longer installed.
    # Default: minimax (existing behavior)
    tts_provider: str = "minimax"

    # ── Kokoro local TTS ────────────────────────────────────────────────
    # Kokoro-82M (Apache 2.0) running on ONNX Runtime. Replaced Piper
    # because Piper reads as flat and robotic -- the complaint was that
    # the voice "lacks emotion and sounds too uniform".
    kokoro_model_dir: Path = Path("./.cache/kokoro")
    kokoro_model_url: str = (
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
        "model-files-v1.1/kokoro-v1.0.onnx"
    )
    kokoro_voices_url: str = (
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
        "model-files-v1.1/voices-v1.0.bin"
    )
    kokoro_default_voice: str = "af_heart"  # grade A, American female
    kokoro_speed: float = 1.0  # 0.5 - 2.0
    # Pacing. Kokoro leaves its own short gap after a full stop, which runs
    # a dialogue together. These top the gap up to what the text asks for.
    # Measured: a longer sentence pause raises the loudness movement of the
    # delivery (rms cv 0.75 -> 0.83) without touching the pitch arc.
    kokoro_sentence_pause: float = 0.35
    kokoro_clause_pause: float = 0.12

    # ── Expression layer ────────────────────────────────────────────────
    # "Lacks emotion, sounds too uniform" is measurable: flat speech has a
    # narrow pitch range and per-sentence loudness that never moves. These
    # knobs drive an expression pass ON TOP of the model's own render --
    # the model's continuous render is the expressive one (see
    # app/services/kokoro_tts.py for the measurement that settled this).
    kokoro_expression_enabled: bool = True
    # Peak-to-peak loudness movement applied per sentence, in dB. This is
    # the part of the delivery that can be varied without touching the
    # voice's timbre.
    kokoro_gain_variation_db: float = 1.5
    # Semitones to shift the CLOSING cadence of the reply by. Above ~1.0
    # the voice starts to sound like it is singing.
    kokoro_pitch_variation: float = 0.8

    # Curated voice list (the reliable ones from the audit)
    curated_voices: list[dict] = Field(
        default_factory=lambda: [
            {"id": "English_Trustworth_Man", "name": "Trustworthy Man", "gender": "male", "f0": 130},
            {"id": "English_magnetic_voiced_man", "name": "Magnetic Man", "gender": "male", "f0": 125},
            {"id": "English_Deep-VoicedGentleman", "name": "Deep-voiced Gentleman", "gender": "male", "f0": 110},
            {"id": "English_Gentle-voiced_man", "name": "Gentle-voiced Man", "gender": "male", "f0": 140},
            {"id": "English_ReservedYoungMan", "name": "Reserved Young Man", "gender": "male", "f0": 145},
            {"id": "English_Jovialman", "name": "Jovial Man", "gender": "male", "f0": 135},
            {"id": "English_Aussie_Bloke", "name": "Aussie Bloke", "gender": "male", "f0": 125},
            {"id": "English_CalmWoman", "name": "Calm Woman", "gender": "female", "f0": 195},
            {"id": "English_captivating_female1", "name": "Captivating Female", "gender": "female", "f0": 195},
            {"id": "English_Upbeat_Woman", "name": "Upbeat Woman", "gender": "female", "f0": 210},
            {"id": "English_LovelyLady", "name": "Lovely Lady", "gender": "female", "f0": 205},
            {"id": "English_Graceful_Lady", "name": "Graceful Lady", "gender": "female", "f0": 200},
            {"id": "English_PlayfulGirl", "name": "Playful Girl", "gender": "female", "f0": 220},
            {"id": "English_WhimsicalGirl", "name": "Whimsical Girl", "gender": "female", "f0": 225},
        ]
    )

    # Subscription tiers (v1: enforcement disabled, but schema is in place)
    free_tier_messages_per_month: int = 20
    pro_tier_price_cents: int = 999
    plus_tier_price_cents: int = 1999

    # Persona / memory
    persona_questionnaire_rounds: int = 5
    memory_retrieval_top_k: int = 5
    memory_relevance_threshold: float = 0.7  # cosine similarity
    # Cosine similarity above which two memories are the SAME fact.
    # At or above this, the new observation refreshes the existing row.
    memory_duplicate_threshold: float = 0.92
    # Cosine similarity above which two memories are the same TOPIC. In
    # between (duplicate_threshold and this), the new observation SUPERSEDES
    # the old one: the old fact's validity window is closed instead of
    # leaving two live facts competing in every retrieval.
    #
    # Measured on the seeded corpus: at a 0.92-only threshold, 14 of 27
    # memories were within 0.80 of another and one cluster held 7
    # re-statements of the same preference.
    #
    # 0.85, not 0.80: at 0.80 the pair ("User likes funny images",
    # "User likes pictures of MJ") merges — and those are DIFFERENT facts.
    # At 0.85 every true duplicate cluster still merges (lowest true pair:
    # 0.854) while that false pair (0.804) stays separate.
    memory_supersede_threshold: float = 0.85
    audio_storage_ttl_seconds: int = 300  # Audio deleted 5 min after transcription
    conversation_history_max_turns: int = 50  # Last N turns kept in context window

    # Backup (v5.3.1) — Fernet-encrypted archive support
    # Generate with:  python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    butler_backup_key: str = ""  # Fernet key (44 chars base64url). Empty = backups disabled
    butler_backup_dir: Path = Path.home() / ".butler" / "backups"  # Where archives are written
    butler_backup_retention_daily: int = 7  # Keep N most recent within 24h
    butler_backup_retention_weekly: int = 4  # Keep N most recent within 7d
    butler_backup_retention_monthly: int = 3  # Keep N most recent within 30d

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"

    @property
    def is_prod(self) -> bool:
        return self.app_env == "prod"

    @property
    def has_backup_key(self) -> bool:
        """True iff a backup encryption key is configured.
        Backups refuse to run without a key (so we never
        silently write plaintext PII to disk)."""
        return bool(self.butler_backup_key)


@lru_cache
def get_settings() -> Settings:
    """Singleton settings instance. Also writes the
    backup-related vars into os.environ so that the
    backup module's os.environ.get() calls see them
    (the module is decoupled from the Settings class to
    keep the import graph simple)."""
    s = Settings()
    if s.butler_backup_key:
        # Re-export to os.environ so the backup module's
        # simpler os.environ.get path picks them up
        os.environ["BUTLER_BACKUP_KEY"] = s.butler_backup_key
    os.environ.setdefault(
        "BUTLER_BACKUP_DIR", str(s.butler_backup_dir)
    )
    return s
