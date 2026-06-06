"""Hybrid retrieval: dense (Chroma cosine) + BM25 → reciprocal rank fusion.

Optional `where` filter for timeline-bounded retrieval (year <= era end_year)
and author filter (e.g., "Feynman" only).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from sqlmodel import Session, select

from app.config import get_settings
from app.deps import get_collection, get_engine
from app.memory.models import Chunk as ChunkRow
from app.rag.bm25_index import build_index
from app.rag.embed import embed_query

log = logging.getLogger(__name__)

RRF_K = 60


@dataclass
class RetrievedChunk:
    chunk_id: str
    text: str
    score: float
    metadata: dict

    def to_citation(self, idx: int) -> dict:
        m = self.metadata
        snippet = self.text[:300] + ("…" if len(self.text) > 300 else "")
        # Build a proper URL
        url = m.get("url", "")
        video_id = m.get("video_id")
        ts = m.get("timestamp_start")
        if video_id:
            url = f"https://www.youtube.com/watch?v={video_id}"
            if ts is not None:
                url += f"&t={int(ts)}s"
        return {
            "n": idx,
            "chunk_id": self.chunk_id,
            "title": m.get("title", "Unknown source"),
            "section": m.get("section"),
            "page": m.get("page"),
            "timestamp_start": m.get("timestamp_start"),
            "timestamp_end": m.get("timestamp_end"),
            "url": url or None,
            "snippet": snippet,
            "source_type": m.get("source_type"),
        }


def _build_where(max_year: int | None, author: str | None) -> dict | None:
    clauses: list[dict] = []
    if max_year is not None:
        clauses.append({"year": {"$lte": max_year}})
    if author:
        clauses.append({"author": author})
    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def retrieve(
    query: str,
    max_year: int | None = None,
    author: str | None = None,
    top_k: int | None = None,
) -> list[RetrievedChunk]:
    s = get_settings()
    top_k = top_k or s.RAG_TOP_K
    where = _build_where(max_year, author)

    # 1) dense
    coll = get_collection("corpus")
    try:
        q_emb = embed_query(query)
    except Exception as e:
        log.warning("embed_query failed; falling back to BM25-only: %s", e)
        q_emb = None

    dense_hits: list[tuple[str, float]] = []
    if q_emb is not None:
        try:
            res = coll.query(
                query_embeddings=[q_emb],
                n_results=s.RAG_DENSE_K,
                where=where,
                include=["distances", "metadatas"],
            )
            ids = (res.get("ids") or [[]])[0]
            distances = (res.get("distances") or [[]])[0]
            # convert cosine distance to similarity in (0,1)
            for cid, d in zip(ids, distances, strict=False):
                dense_hits.append((cid, max(0.0, 1.0 - float(d))))
        except Exception as e:
            log.warning("chroma query failed: %s", e)

    # 2) BM25
    idx = build_index()
    bm25_hits = idx.query(query, s.RAG_BM25_K)

    # 3) Reciprocal rank fusion
    rrf: dict[str, float] = {}
    for rank, (cid, _) in enumerate(dense_hits):
        rrf[cid] = rrf.get(cid, 0.0) + 1.0 / (RRF_K + rank + 1)
    for rank, (cid, _) in enumerate(bm25_hits):
        rrf[cid] = rrf.get(cid, 0.0) + 1.0 / (RRF_K + rank + 1)

    fused = sorted(rrf.items(), key=lambda kv: kv[1], reverse=True)
    if not fused:
        return []

    # 4) Hydrate from SQLite (we have texts and metadata mirrored there)
    take_ids = [cid for cid, _ in fused[: top_k * 2]]
    with Session(get_engine()) as session:
        rows = session.exec(select(ChunkRow).where(ChunkRow.chunk_id.in_(take_ids))).all()
    by_id = {r.chunk_id: r for r in rows}

    out: list[RetrievedChunk] = []
    for cid, score in fused:
        row = by_id.get(cid)
        if row is None:
            continue
        try:
            meta = json.loads(row.metadata_json)
        except Exception:
            meta = {}
        # Re-apply the year filter post-hoc in case BM25 surfaced something Chroma's
        # where clause filtered out. (BM25 has no metadata filter natively.)
        if max_year is not None and isinstance(meta.get("year"), int) and meta["year"] > max_year:
            continue
        if author and meta.get("author") and meta["author"] != author:
            continue
        out.append(
            RetrievedChunk(chunk_id=cid, text=row.text, score=score, metadata=meta)
        )
        if len(out) >= top_k:
            break

    return out
