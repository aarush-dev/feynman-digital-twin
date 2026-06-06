"""Long-term memory retrieval at every turn:

- vector-search `memory_facts` for top-K facts relevant to the current query
- vector-search `session_summaries` for past sessions relevant to the query
- always-on top-3 most-accessed `semantic_user` facts
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlmodel import Session, select

from app.config import get_settings
from app.deps import get_collection, get_engine
from app.memory.models import LongTermFact, SessionRow
from app.rag.embed import embed_query

log = logging.getLogger(__name__)


def always_on_facts(user_id: str, limit: int = 3) -> list[str]:
    with Session(get_engine()) as s:
        rows = s.exec(
            select(LongTermFact)
            .where(LongTermFact.user_id == user_id)
            .where(LongTermFact.category == "semantic_user")
            .where(LongTermFact.superseded_by.is_(None))  # type: ignore[union-attr]
            .order_by(LongTermFact.access_count.desc())
        ).all()
    return [r.fact_text for r in rows[:limit]]


def _bump_access(ids: list[str]) -> None:
    if not ids:
        return
    with Session(get_engine()) as s:
        for fid in ids:
            row = s.get(LongTermFact, fid)
            if row is not None:
                row.access_count += 1
                row.last_accessed_at = datetime.utcnow()
        s.commit()


def retrieve_memory_for_turn(
    user_id: str,
    query: str,
    top_facts: int = 5,
    top_summaries: int = 2,
) -> tuple[list[str], list[str]]:
    """Returns (facts, past_session_summaries) for this turn."""
    try:
        q_emb = embed_query(query)
    except Exception as e:
        log.warning("memory embed_query failed: %s", e)
        return [], []

    facts: list[str] = []
    summaries: list[str] = []

    # Facts
    try:
        coll = get_collection("memory_facts")
        res = coll.query(
            query_embeddings=[q_emb],
            n_results=top_facts * 3,
            where={"user_id": user_id},
            include=["documents", "metadatas"],
        )
        docs = (res.get("documents") or [[]])[0]
        ids = (res.get("ids") or [[]])[0]
        # Drop superseded ones (we don't filter chroma-side because metadata isn't ID-aligned to chroma)
        with Session(get_engine()) as s:
            keep_ids: list[str] = []
            kept_docs: list[str] = []
            for fid, doc in zip(ids, docs, strict=False):
                row = s.get(LongTermFact, fid)
                if row and row.superseded_by is None:
                    keep_ids.append(fid)
                    kept_docs.append(doc)
                if len(keep_ids) >= top_facts:
                    break
        _bump_access(keep_ids)
        facts = kept_docs
    except Exception as e:
        log.warning("memory_facts query failed: %s", e)

    # Past session summaries (other sessions, same user)
    try:
        coll = get_collection("session_summaries")
        res = coll.query(
            query_embeddings=[q_emb],
            n_results=top_summaries * 2,
            where={"user_id": user_id},
            include=["documents", "metadatas"],
        )
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        for doc, m in zip(docs, metas, strict=False):
            if not doc:
                continue
            summaries.append(doc)
            if len(summaries) >= top_summaries:
                break
    except Exception as e:
        log.warning("session_summaries query failed: %s", e)

    return facts, summaries


def all_facts_for_dashboard(user_id: str) -> list[LongTermFact]:
    with Session(get_engine()) as s:
        rows = s.exec(
            select(LongTermFact)
            .where(LongTermFact.user_id == user_id)
            .order_by(LongTermFact.created_at.desc())
        ).all()
    return list(rows)


def recent_session_summaries_for_user(user_id: str, limit: int = 5) -> list[SessionRow]:
    with Session(get_engine()) as s:
        rows = s.exec(
            select(SessionRow)
            .where(SessionRow.user_id == user_id)
            .where(SessionRow.rolling_summary != "")
            .order_by(SessionRow.started_at.desc())
        ).all()
    return list(rows)[:limit]
