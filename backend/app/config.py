from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _select_env_file() -> str:
    profile = os.environ.get("APP_ENV", "testing").lower()
    if profile not in {"testing", "production"}:
        raise ValueError(f"APP_ENV must be 'testing' or 'production', got: {profile}")
    return f".env.{profile}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_select_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "testing"

    # Models
    TEXT_MODEL: str = "gemma-4-31b-it"
    TEXT_MODEL_FALLBACK: str | None = None
    # Structured output (memory extraction, summarization) — defaults to a reliable
    # JSON-capable model, regardless of which model is used for user-facing chat.
    UTILITY_MODEL: str = "gemma-4-31b-it"
    LIVE_AUDIO_MODEL: str = "gemini-2.5-flash-native-audio-latest"
    EMBEDDING_MODEL: str = "gemini-embedding-001"
    EMBEDDING_DIM: int = 3072

    GOOGLE_API_KEY: str = ""

    # Corpus / behavior
    CORPUS_SUBSET: str = "full"
    EMBED_CACHE: bool = True
    LLM_REPLAY_CACHE: bool = False
    TRACE_LEVEL: str = "INFO"
    MEMORY_EXTRACT_TRIGGER: str = "session_end"
    ENABLE_VOICE: bool = True

    # Storage paths
    CHROMA_DIR: str = "../data/chroma"
    SQLITE_PATH: str = "../data/sqlite/twin.db"
    EMBED_CACHE_PATH: str = "../data/cache/embeddings"
    TRACE_DIR: str = "../data/traces"

    # Retrieval
    RAG_TOP_K: int = 8
    RAG_DENSE_K: int = 20
    RAG_BM25_K: int = 20
    SHORT_TERM_BUFFER_TURNS: int = 20
    SHORT_TERM_SUMMARY_BATCH: int = 10
    LONG_TERM_CONFIDENCE_FLOOR: float = 0.6
    SESSION_IDLE_TIMEOUT_SEC: int = 600

    # Server
    HOST: str = "127.0.0.1"
    PORT: int = 8000
    CORS_ORIGINS: str = "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    def resolve_path(self, relative: str) -> Path:
        base = Path(__file__).resolve().parent.parent
        return (base / relative).resolve()


@lru_cache
def get_settings() -> Settings:
    return Settings()
