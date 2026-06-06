"""Long-term fact extraction at session end.

Reads the session's turns, runs a Pydantic-typed Gemini call to extract a
structured list of facts in three categories:
  - semantic_user  : stable facts about the user
  - procedural     : preferences for how the twin should behave with this user
  - episodic       : single-line summary of what was discussed

Each fact gets a confidence in [0, 1]; facts below the configured floor are
dropped. New facts that contradict existing ones set `superseded_by` instead
of being deleted (auditability for the memory dashboard).
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime

from google import genai
from google.genai import types as genai_types
from pydantic import BaseModel, Field
from sqlmodel import Session, select
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.config import get_settings
from app.deps import get_collection, get_engine
from app.memory.models import LongTermFact, SessionRow, Turn
from app.rag.embed import embed_texts

log = logging.getLogger(__name__)


class _ExtractedFact(BaseModel):
    category: str = Field(description="One of: semantic_user, procedural, episodic")
    text: str = Field(description="A single declarative fact, written from the assistant's perspective")
    confidence: float = Field(ge=0.0, le=1.0)


class _ExtractionResult(BaseModel):
    facts: list[_ExtractedFact]
    session_summary: str = Field(description="A 1–3 sentence summary of the session's themes")


_INSTRUCTIONS = """\
You read a conversation between a user and a digital twin of Richard Feynman.
Extract a JSON object with two fields:

1. `facts`: A list of declarative facts the *twin* should remember about this *user*
   for future sessions. Each fact has:
   - `category`: one of
       * `semantic_user`  — stable facts about the user (name, role, background, interests)
       * `procedural`     — preferences for how the twin should communicate with this user
       * `episodic`       — short note about a MAJOR, significant topic discussed (1 sentence)
   - `text`: written in third person, from the twin's perspective. e.g.
       "The user is a graduate student studying condensed matter physics."
       "The user prefers analogies before equations."
       "We had a deep discussion about the principle of least action and the path integral."
   - `confidence`: 0.0 to 1.0. Reserve >0.8 only for things the user stated explicitly.

2. `session_summary`: a 1–3 sentence neutral summary of what this session covered.

CRITICAL CONSTRAINTS FOR FACT EXTRACTION:
- Be EXTREMELY picky. Do NOT extract minor, trivial, or passing conversational details.
- If a detail will not be highly useful for personalizing a future conversation, DO NOT extract it.
- Do NOT invent facts. Do NOT include claims about physics or Feynman himself.
- For `episodic` facts, only extract major milestones. If it was just a quick question, rely on the `session_summary` instead.
- If the conversation had no highly significant extractable user facts, return an empty list and just fill out the `session_summary`.
"""


def _client() -> genai.Client:
    # Fresh client per call + SDK retries disabled — same rationale as in
    # app/rag/embed.py. We handle retries ourselves.
    s = get_settings()
    return genai.Client(
        api_key=s.GOOGLE_API_KEY,
        http_options=genai_types.HttpOptions(
            retry_options=genai_types.HttpRetryOptions(attempts=1),
        ),
    )



def _load_existing(user_id: str) -> list[LongTermFact]:
    with Session(get_engine()) as s:
        return s.exec(
            select(LongTermFact)
            .where(LongTermFact.user_id == user_id)
            .where(LongTermFact.superseded_by.is_(None))  # type: ignore[union-attr]
        ).all()


def _supersedes(existing_text: str, new_text: str) -> bool:
    """Light heuristic for whether `new_text` supersedes `existing_text`."""
    a = existing_text.lower()
    b = new_text.lower()
    # share at least two non-stopword tokens of length >= 4
    a_words = {w for w in a.split() if len(w) >= 4}
    b_words = {w for w in b.split() if len(w) >= 4}
    overlap = a_words & b_words
    if len(overlap) < 2:
        return False
    # contradiction signal: number/yes-no/role differs by a key token
    return existing_text != new_text and (a[:30] != b[:30])


def write_fact_immediately(
    user_id: str,
    fact_text: str,
    category: str,
    session_id: str,
    confidence: float = 1.0,
) -> bool:
    """Write a single fact immediately (called from tool use during a turn).
    Returns True if inserted, False if a near-duplicate already exists."""
    s = get_settings()
    engine = get_engine()

    # Fast exact-match check first
    existing = _load_existing(user_id)
    if any(e.fact_text == fact_text and e.category == category for e in existing):
        log.info("Exact duplicate fact skipped: %r", fact_text[:60])
        return False

    # Semantic similarity check via embedding
    new_emb = None
    try:
        new_emb = embed_texts([fact_text], task_type="RETRIEVAL_DOCUMENT")[0]
        coll = get_collection("memory_facts")
        if existing:
            res = coll.query(
                query_embeddings=[new_emb],
                n_results=min(5, len(existing)),
                where={"user_id": user_id},
                include=["documents", "metadatas", "distances"],
            )
            distances = (res.get("distances") or [[]])[0]
            # distance < 0.15 means very similar (ChromaDB L2 distance on normalized vectors)
            if distances and distances[0] < 0.15:
                log.info("Near-duplicate fact skipped (dist=%.3f): %r", distances[0], fact_text[:60])
                return False
    except Exception as e:
        log.warning("semantic dedup check failed (will insert anyway): %s", e)

    new_id = f"fact_{uuid.uuid4().hex[:12]}"
    now = datetime.utcnow()

    # Supersede any matching-category fact with high token overlap
    with Session(engine) as session:
        for e in existing:
            if e.category == category and _supersedes(e.fact_text, fact_text):
                db_row = session.get(LongTermFact, e.id)
                if db_row is not None:
                    db_row.superseded_by = new_id
        session.add(
            LongTermFact(
                id=new_id,
                user_id=user_id,
                fact_text=fact_text,
                category=category,
                source_session_id=session_id,
                confidence=confidence,
                created_at=now,
                last_accessed_at=now,
                access_count=0,
            )
        )
        session.commit()

    # Upsert embedding to ChromaDB
    if new_emb is not None:
        try:
            coll = get_collection("memory_facts")
            coll.upsert(
                ids=[new_id],
                documents=[fact_text],
                embeddings=[new_emb],
                metadatas=[{
                    "user_id": user_id,
                    "category": category,
                    "confidence": confidence,
                    "created_at": now.isoformat(),
                }],
            )
        except Exception as e:
            log.warning("memory_facts embedding failed for immediate write: %s", e)

    log.info("Immediately saved fact [%s] %r (conf=%.2f)", category, fact_text[:60], confidence)
    return True


async def extract_and_write(session_id: str) -> dict:
    """Extract facts from a session and persist them. Returns a stats dict."""
    s = get_settings()
    engine = get_engine()

    with Session(engine) as session:
        sess = session.get(SessionRow, session_id)
        if sess is None:
            return {"status": "no_session"}
        user_id = sess.user_id
        turns = session.exec(
            select(Turn).where(Turn.session_id == session_id).order_by(Turn.ts)
        ).all()
        # Include any prior rolling_summary so the extractor sees the full arc
        rolling = sess.rolling_summary or ""

    if not turns:
        return {"status": "empty_session"}

    transcript_lines: list[str] = []
    if rolling:
        transcript_lines.append(f"(earlier in this session): {rolling}")
    for t in turns:
        role = "User" if t.role == "user" else "Feynman"
        transcript_lines.append(f"{role}: {t.content}")
    transcript = "\n".join(transcript_lines)

    contents = f"{_INSTRUCTIONS}\n\n=== Conversation ===\n{transcript}\n=== End ==="

    @retry(
        stop=stop_after_attempt(6),
        wait=wait_exponential(multiplier=2, min=2, max=30),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    )
    def _call_sync(model: str) -> _ExtractionResult:
        # Bind to a local — genai.Client.__del__ closes its httpx client when
        # GC'd; keep the reference alive for the whole request.
        c = _client()
        res = c.models.generate_content(
            model=model,
            contents=contents,
            config=genai_types.GenerateContentConfig(
                temperature=0.1,
                response_mime_type="application/json",
                response_schema=_ExtractionResult,
            ),
        )
        if getattr(res, "parsed", None):
            return res.parsed
        text = (res.text or "").strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1] if "\n" in text else text
            text = text.rstrip("`").rstrip()
            if text.startswith("json"):
                text = text[4:].lstrip()
        return _ExtractionResult.model_validate_json(text)

    try:
        parsed = await asyncio.to_thread(_call_sync, s.UTILITY_MODEL)
    except Exception as e:
        log.exception("extraction failed after retries: %s", e)
        return {"status": "extraction_error", "error": str(e)}

    log.info("extracted %d facts, summary: %r", len(parsed.facts), parsed.session_summary[:80])

    # Filter by confidence floor
    fresh = [f for f in parsed.facts if f.confidence >= s.LONG_TERM_CONFIDENCE_FLOOR]

    # Persist facts + handle supersession. Snapshot the rows' data inside the
    # session block so we don't touch detached instances after commit.
    existing = _load_existing(user_id)
    inserted = 0
    superseded = 0
    new_snapshots: list[dict] = []
    with Session(engine) as session:
        for f in fresh:
            if any(e.fact_text == f.text and e.category == f.category for e in existing):
                continue
            # Semantic dedup: skip near-duplicates
            try:
                _emb = embed_texts([f.text], task_type="RETRIEVAL_DOCUMENT")[0]
                _coll = get_collection("memory_facts")
                if existing:
                    _res = _coll.query(
                        query_embeddings=[_emb],
                        n_results=min(5, len(existing)),
                        where={"user_id": user_id},
                        include=["distances"],
                    )
                    _dists = (_res.get("distances") or [[]])[0]
                    if _dists and _dists[0] < 0.15:
                        log.info("Skipping near-duplicate at session-end (dist=%.3f): %r", _dists[0], f.text[:60])
                        continue
            except Exception as _dedup_e:
                log.warning("session-end semantic dedup failed: %s", _dedup_e)
                _emb = None
            new_id = f"fact_{uuid.uuid4().hex[:12]}"
            for e in existing:
                if e.category == f.category and _supersedes(e.fact_text, f.text):
                    db_row = session.get(LongTermFact, e.id)
                    if db_row is not None:
                        db_row.superseded_by = new_id
                        superseded += 1
            now = datetime.utcnow()
            session.add(
                LongTermFact(
                    id=new_id,
                    user_id=user_id,
                    fact_text=f.text,
                    category=f.category,
                    source_session_id=session_id,
                    confidence=f.confidence,
                    created_at=now,
                    last_accessed_at=now,
                    access_count=0,
                )
            )
            new_snapshots.append(
                {
                    "id": new_id,
                    "user_id": user_id,
                    "fact_text": f.text,
                    "category": f.category,
                    "confidence": f.confidence,
                    "created_at": now.isoformat(),
                }
            )
            inserted += 1

        sess = session.get(SessionRow, session_id)
        if sess is not None:
            if sess.rolling_summary and len(sess.rolling_summary) > 20:
                try:
                    _merge_client = _client()
                    _merge_res = _merge_client.models.generate_content(
                        model=s.UTILITY_MODEL,
                        contents=(
                            "Merge these two session summaries into ONE concise 2-3 sentence summary. "
                            "Preserve all user facts (name, role, interests) and main topics. "
                            "Do not add new content. Output only the merged summary.\n\n"
                            f"Summary A: {sess.rolling_summary}\n\nSummary B: {parsed.session_summary}"
                        ),
                        config=genai_types.GenerateContentConfig(temperature=0.1, max_output_tokens=200),
                    )
                    _ = _merge_client  # keep alive
                    merged = (_merge_res.text or "").strip()
                    sess.rolling_summary = merged if merged else parsed.session_summary
                except Exception as _merge_e:
                    log.warning("summary merge failed, appending: %s", _merge_e)
                    sess.rolling_summary = (sess.rolling_summary + "\n" + parsed.session_summary).strip()
            else:
                sess.rolling_summary = parsed.session_summary
            if sess.ended_at is None:
                sess.ended_at = datetime.utcnow()
        session.commit()

    if new_snapshots:
        try:
            texts = [r["fact_text"] for r in new_snapshots]
            embeddings = embed_texts(texts, task_type="RETRIEVAL_DOCUMENT")
            coll = get_collection("memory_facts")
            coll.upsert(
                ids=[r["id"] for r in new_snapshots],
                documents=texts,
                embeddings=embeddings,
                metadatas=[
                    {
                        "user_id": r["user_id"],
                        "category": r["category"],
                        "confidence": r["confidence"],
                        "created_at": r["created_at"],
                    }
                    for r in new_snapshots
                ],
            )
        except Exception as e:
            log.warning("memory_facts embedding failed (will retry next session): %s", e)

    # Embed and persist session summary → session_summaries collection
    try:
        if parsed.session_summary.strip():
            emb = embed_texts([parsed.session_summary], task_type="RETRIEVAL_DOCUMENT")[0]
            coll = get_collection("session_summaries")
            coll.upsert(
                ids=[session_id],
                documents=[parsed.session_summary],
                embeddings=[emb],
                metadatas=[{"user_id": user_id, "session_id": session_id}],
            )
            with Session(engine) as session:
                sess = session.get(SessionRow, session_id)
                if sess:
                    sess.summary_embedding_id = session_id
                    session.commit()
    except Exception as e:
        log.warning("session_summary embedding failed: %s", e)

    return {
        "status": "ok",
        "inserted": inserted,
        "superseded": superseded,
        "session_summary": parsed.session_summary,
    }
