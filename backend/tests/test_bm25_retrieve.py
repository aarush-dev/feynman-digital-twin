"""Smoke test for BM25 retrieval against a synthetic in-SQLite corpus.

Does NOT call the embedding API — we monkeypatch the dense path away and
verify the BM25 + RRF path returns the expected chunk.
"""

import json
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings
from app.memory.models import Chunk as ChunkRow
from app.rag import bm25_index, retrieve as retrieve_mod


@pytest.fixture()
def synthetic_db(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_path}")
    SQLModel.metadata.create_all(engine)

    rows = [
        ("a:c0001", "a", "The principle of least action says the action is stationary along the path a particle takes.", {"title": "Lectures Vol II", "year": 1964, "author": "Feynman", "section": "Ch. 19"}),
        ("a:c0002", "a", "Conservation of energy is a deep idea about symmetry.", {"title": "Lectures Vol I", "year": 1963, "author": "Feynman"}),
        ("b:c0001", "b", "I joined the Manhattan project at Los Alamos.", {"title": "Surely You're Joking", "year": 1985, "author": "Feynman"}),
        ("c:c0001", "c", "The O-rings on the shuttle did not seal at low temperature.", {"title": "Rogers Appendix F", "year": 1986, "author": "Feynman"}),
    ]
    with Session(engine) as s:
        for cid, sid, text, meta in rows:
            s.add(ChunkRow(chunk_id=cid, source_id=sid, text=text, metadata_json=json.dumps(meta)))
        s.commit()

    # Point app deps + bm25_index at this engine
    from app import deps as deps_mod

    monkeypatch.setattr(deps_mod, "get_engine", lambda: engine)
    monkeypatch.setattr(retrieve_mod, "get_engine", lambda: engine)
    monkeypatch.setattr(bm25_index, "get_engine", lambda: engine)
    bm25_index.invalidate()

    # disable dense path (no API key required for this test)
    monkeypatch.setattr(retrieve_mod, "embed_query", lambda *a, **kw: None)

    class _StubColl:
        def query(self, **kwargs):
            return {"ids": [[]], "distances": [[]], "metadatas": [[]]}

    monkeypatch.setattr(retrieve_mod, "get_collection", lambda name: _StubColl())
    # smaller top_k for synthetic corpus
    s = get_settings()
    monkeypatch.setattr(s, "RAG_TOP_K", 3)
    monkeypatch.setattr(s, "RAG_DENSE_K", 5)
    monkeypatch.setattr(s, "RAG_BM25_K", 5)
    yield


def test_bm25_finds_least_action(synthetic_db):
    hits = retrieve_mod.retrieve("principle of least action")
    assert hits, "expected at least one hit"
    assert hits[0].chunk_id == "a:c0001"


def test_year_filter_excludes_post_era_sources(synthetic_db):
    # set era to 1965 — should exclude the 1985 Surely You're Joking and the 1986 Rogers
    hits = retrieve_mod.retrieve("Manhattan project Los Alamos", max_year=1965)
    assert all(h.metadata.get("year", 9999) <= 1965 for h in hits)


def test_author_filter(synthetic_db):
    hits = retrieve_mod.retrieve("O-rings", author="Feynman")
    assert hits, "expected at least one Feynman-authored hit"
    assert all(h.metadata.get("author") == "Feynman" for h in hits)
