from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings
from sqlmodel import Session, SQLModel, create_engine

from app.config import Settings, get_settings


def init_storage(settings: Settings) -> None:
    """Ensure data directories exist and SQLite tables are created."""
    for rel in (settings.CHROMA_DIR, settings.EMBED_CACHE_PATH, settings.TRACE_DIR):
        get_settings().resolve_path(rel).mkdir(parents=True, exist_ok=True)
    sqlite_path = settings.resolve_path(settings.SQLITE_PATH)
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)

    from app.memory import models  # noqa: F401 — register tables
    from sqlalchemy import text

    engine = get_engine()
    SQLModel.metadata.create_all(engine)

    # Additive column migrations (idempotent)
    with engine.connect() as conn:
        existing = {r[1] for r in conn.execute(text("PRAGMA table_info(turns)")).fetchall()}
        if "thinking" not in existing:
            conn.execute(text("ALTER TABLE turns ADD COLUMN thinking TEXT NOT NULL DEFAULT ''"))
            conn.commit()


@lru_cache
def get_engine():
    settings = get_settings()
    sqlite_path = settings.resolve_path(settings.SQLITE_PATH)
    url = f"sqlite:///{sqlite_path}"
    return create_engine(url, echo=False, connect_args={"check_same_thread": False})


def get_session() -> Session:
    return Session(get_engine())


@lru_cache
def get_chroma() -> chromadb.api.ClientAPI:
    settings = get_settings()
    chroma_dir: Path = settings.resolve_path(settings.CHROMA_DIR)
    chroma_dir.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(
        path=str(chroma_dir),
        settings=ChromaSettings(anonymized_telemetry=False, allow_reset=False),
    )


def get_collection(name: str):
    client = get_chroma()
    return client.get_or_create_collection(name=name, metadata={"hnsw:space": "cosine"})
