from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel


class User(SQLModel, table=True):
    __tablename__ = "users"
    id: str = Field(primary_key=True)
    display_name: str | None = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class SessionRow(SQLModel, table=True):
    __tablename__ = "sessions"
    id: str = Field(primary_key=True)
    user_id: str = Field(foreign_key="users.id", index=True)
    started_at: datetime = Field(default_factory=datetime.utcnow)
    ended_at: datetime | None = None
    rolling_summary: str = ""
    summary_embedding_id: str | None = None
    era: str = "default"
    turn_count: int = 0


class Turn(SQLModel, table=True):
    __tablename__ = "turns"
    id: str = Field(primary_key=True)
    session_id: str = Field(foreign_key="sessions.id", index=True)
    role: str  # 'user' | 'assistant' | 'system'
    content: str
    thinking: str = ""
    ts: datetime = Field(default_factory=datetime.utcnow)
    citations_json: str = "[]"
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0


class LongTermFact(SQLModel, table=True):
    __tablename__ = "long_term_facts"
    id: str = Field(primary_key=True)
    user_id: str = Field(foreign_key="users.id", index=True)
    fact_text: str
    category: str  # 'semantic_user' | 'episodic' | 'procedural'
    source_session_id: str | None = None
    source_turn_id: str | None = None
    confidence: float = 1.0
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_accessed_at: datetime = Field(default_factory=datetime.utcnow)
    access_count: int = 0
    superseded_by: str | None = None


class Chunk(SQLModel, table=True):
    __tablename__ = "chunks"
    chunk_id: str = Field(primary_key=True)
    source_id: str = Field(index=True)
    text: str
    metadata_json: str = "{}"
