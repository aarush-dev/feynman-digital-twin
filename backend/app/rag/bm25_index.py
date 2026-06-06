"""In-memory BM25 over the SQLite-mirrored chunks. Rebuilt on first call after
process start; small enough to keep resident."""

from __future__ import annotations

import re
from dataclasses import dataclass

from rank_bm25 import BM25Okapi
from sqlmodel import Session, select

from app.deps import get_engine
from app.memory.models import Chunk as ChunkRow

_WORD = re.compile(r"[A-Za-z][A-Za-z\-']{1,}")


def _tokenize(text: str) -> list[str]:
    return [t.lower() for t in _WORD.findall(text)]


@dataclass
class BM25Index:
    ids: list[str]
    bm25: BM25Okapi

    def query(self, q: str, top_k: int) -> list[tuple[str, float]]:
        tokens = _tokenize(q)
        if not tokens:
            return []
        scores = self.bm25.get_scores(tokens)
        # argsort desc
        ranked = sorted(zip(self.ids, scores, strict=False), key=lambda kv: kv[1], reverse=True)
        return ranked[:top_k]


_cached: BM25Index | None = None


def build_index(force: bool = False) -> BM25Index:
    global _cached
    if _cached is not None and not force:
        return _cached
    with Session(get_engine()) as s:
        rows = s.exec(select(ChunkRow.chunk_id, ChunkRow.text)).all()
    ids: list[str] = []
    corpus_tokens: list[list[str]] = []
    for cid, text in rows:
        ids.append(cid)
        corpus_tokens.append(_tokenize(text))
    if not ids:
        # build an empty index that returns nothing
        _cached = BM25Index(ids=[], bm25=BM25Okapi([[""]]))
        return _cached
    _cached = BM25Index(ids=ids, bm25=BM25Okapi(corpus_tokens))
    return _cached


def invalidate() -> None:
    global _cached
    _cached = None
