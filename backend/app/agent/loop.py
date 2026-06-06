"""Agent turn loop. One function, `run_chat_turn`, that:

  1. Resolves era → year for retrieval filter.
  2. Retrieves RAG chunks + memory facts + past-session summaries.
  3. Assembles a layered prompt (see prompts.py).
  4. Streams a response from the configured text model.
  5. Persists the turn pair (user + assistant) with citations.

Memory writes (long-term fact extraction) happen at session end, not here.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from sqlmodel import Session, select

from app.config import get_settings
from app.deps import get_engine
from app.agent.prompts import PromptInputs, build_system_prompt, build_user_turn_contents
from app.memory.long_term import always_on_facts, retrieve_memory_for_turn
from app.memory.models import LongTermFact, SessionRow, Turn, User
from app.memory.short_term import maybe_summarize_old_turns
from app.persona.feynman import era_year
from app.rag.retrieve import retrieve

log = logging.getLogger(__name__)

def get_genai_client() -> genai.Client:
    """Returns a fresh genai client with SDK retries disabled. We handle retries
    ourselves to avoid the SDK's internal sync/async client cross-contamination
    that leaves httpx clients in a 'closed' state after a 5xx."""
    s = get_settings()
    if not s.GOOGLE_API_KEY:
        raise RuntimeError("GOOGLE_API_KEY not set in active .env profile")
    return genai.Client(
        api_key=s.GOOGLE_API_KEY,
        http_options=genai_types.HttpOptions(
            retry_options=genai_types.HttpRetryOptions(attempts=1),
        ),
    )


@dataclass
class TurnEvent:
    type: str  # 'meta' | 'token' | 'done' | 'error'
    data: dict


def _ensure_user_and_session(user_id: str, session_id: str | None, era: str) -> str:
    """Create the user row if missing and the session row if missing. Returns session_id."""
    engine = get_engine()
    with Session(engine) as s:
        if not s.get(User, user_id):
            s.add(User(id=user_id))
        sid = session_id
        if not sid or not s.get(SessionRow, sid):
            sid = sid or f"sess_{uuid.uuid4().hex[:12]}"
            s.add(SessionRow(id=sid, user_id=user_id, era=era))
        else:
            row = s.get(SessionRow, sid)
            if row and row.era != era:
                row.era = era
        s.commit()
    return sid


def _load_rolling_buffer(session_id: str) -> list[dict]:
    s = get_settings()
    with Session(get_engine()) as session:
        rows = session.exec(
            select(Turn).where(Turn.session_id == session_id).order_by(Turn.ts)
        ).all()
    # Keep only the last N turns verbatim. (Summarization of older turns is wired in Phase 3.)
    rows = rows[-s.SHORT_TERM_BUFFER_TURNS :]
    return [{"role": r.role, "content": r.content} for r in rows if r.role != "system"]


def _persist_turn(
    session_id: str,
    role: str,
    content: str,
    citations: list[dict],
    thinking: str = "",
    tokens_in: int = 0,
    tokens_out: int = 0,
    latency_ms: int = 0,
) -> str:
    tid = f"turn_{uuid.uuid4().hex[:12]}"
    with Session(get_engine()) as s:
        s.add(
            Turn(
                id=tid,
                session_id=session_id,
                role=role,
                content=content,
                thinking=thinking,
                citations_json=json.dumps(citations),
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                latency_ms=latency_ms,
            )
        )
        row = s.get(SessionRow, session_id)
        if row:
            row.turn_count = (row.turn_count or 0) + 1
        s.commit()
    return tid


_MEMORY_TOOL: list[dict] = [
    {
        "function_declarations": [
            {
                "name": "save_memory",
                "description": (
                    "Save an important fact about this user to long-term memory. "
                    "Call this when the user tells you: their name, job title, field of study, "
                    "university, country, or any explicit preference about how you should talk to them. "
                    "Do NOT call for passing physics questions or trivial conversational details. "
                    "Only save things the user will want you to remember in future sessions."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "fact": {
                            "type": "string",
                            "description": "The fact, written in third person: 'The user is a physics undergrad at DTU, India.'",
                        },
                        "category": {
                            "type": "string",
                            "enum": ["semantic_user", "procedural"],
                            "description": "semantic_user for stable facts about who they are; procedural for how they want to be spoken to.",
                        },
                    },
                    "required": ["fact", "category"],
                },
            }
        ]
    }
]


async def run_chat_turn(
    user_id: str, session_id: str | None, message: str, era: str
) -> AsyncIterator[TurnEvent]:
    s = get_settings()
    t0 = time.perf_counter()

    sid = _ensure_user_and_session(user_id, session_id, era)

    # Emit immediately so the frontend can render the assistant bubble right away
    yield TurnEvent(type="start", data={"session_id": sid})

    # 1. Retrieve (Dynamic)
    max_year = era_year(era) if era and era != "default" else None
    
    # Fast classification step to decide if and how many sources are needed
    try:
        decide_client = get_genai_client()
        decide_prompt = (
            "Analyze this user message. Does it require looking up facts about physics, "
            "Feynman's life, or his quotes? If it's a simple greeting or conversation, "
            "respond 0. Otherwise, respond with an integer between 1 and 15 indicating "
            "how many sources should be retrieved based on the complexity of the question. "
            f"Only output the integer. User message: {message}"
        )
        decide_resp = await decide_client.aio.models.generate_content(
            model="gemini-2.5-flash", contents=decide_prompt
        )
        import re
        limit_match = re.search(r'\d+', decide_resp.text)
        limit = int(limit_match.group()) if limit_match else 8
        limit = min(max(limit, 0), 15)
    except Exception as e:
        log.warning("Dynamic limit classification failed: %s", e)
        limit = 8

    try:
        chunks = retrieve(message, max_year=max_year, top_k=limit) if limit > 0 else []
    except Exception as e:
        log.warning("retrieval failed: %s", e)
        chunks = []
    
    citations = [c.to_citation(i + 1) for i, c in enumerate(chunks)]
    # also attach raw text on the prompt-side dict
    retrieved_for_prompt = []
    for i, c in enumerate(chunks):
        d = c.to_citation(i + 1)
        d["text"] = c.text
        retrieved_for_prompt.append(d)

    # 2. Memory blocks
    always_on = always_on_facts(user_id)
    retrieved_facts, past_summaries = retrieve_memory_for_turn(user_id, message)
    # Filter out summaries from the current session (we have the rolling buffer for that)
    past_summaries = [s for s in past_summaries if sid not in s]

    # 3. Rolling buffer (prior turns in this session, excluding the new message).
    # If the session has overflowed, summarize the oldest batch first.
    try:
        maybe_summarize_old_turns(sid)
    except Exception as e:
        log.warning("rolling summarization failed (non-fatal): %s", e)
    buffer = _load_rolling_buffer(sid)
    include_few_shots = len([t for t in buffer if t["role"] == "assistant"]) < 5

    # 4. Persist the user turn now (so it appears in /citations and audit even on failure)
    user_turn_id = _persist_turn(sid, "user", message, [])

    yield TurnEvent(
        type="meta",
        data={
            "session_id": sid,
            "turn_id": user_turn_id,
            "citations": citations,
            "era": era,
        },
    )

    # 5. Build prompt
    pi = PromptInputs(
        user_message=message,
        era_id=era,
        retrieved=retrieved_for_prompt,
        always_on_facts=always_on,
        retrieved_facts=retrieved_facts,
        past_session_summaries=past_summaries,
        rolling_buffer=buffer,
        include_few_shots=include_few_shots,
    )
    system_prompt = build_system_prompt(pi)
    contents = build_user_turn_contents(pi)

    # 6. Stream — fresh client per attempt; we retry on 5xx ourselves since the
    # SDK's internal retry leaves httpx clients in a closed state.
    # Yields ("thinking", text) or ("token", text) tuples.
    async def _stream_with(model: str, max_attempts: int = 3):
        config = genai_types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.7,
            max_output_tokens=2048,
            thinking_config=genai_types.ThinkingConfig(include_thoughts=True),
            tools=_MEMORY_TOOL,
        )
        last_err: Exception | None = None
        for attempt in range(max_attempts):
            try:
                client = get_genai_client()
                stream = await client.aio.models.generate_content_stream(
                    model=model, contents=contents, config=config
                )
                async for chunk in stream:
                    if not chunk.candidates:
                        continue
                    for part in (chunk.candidates[0].content.parts or []):
                        # Handle save_memory tool calls inline
                        if getattr(part, "function_call", None):
                            fc = part.function_call
                            if fc.name == "save_memory":
                                args = dict(fc.args or {})
                                fact_text = args.get("fact", "").strip()
                                category = args.get("category", "semantic_user")
                                if fact_text:
                                    try:
                                        from app.memory.extractor import write_fact_immediately
                                        write_fact_immediately(
                                            user_id=user_id,
                                            fact_text=fact_text,
                                            category=category,
                                            session_id=sid,
                                            confidence=1.0,
                                        )
                                        log.info("save_memory: saved %r (%s)", fact_text[:60], category)
                                    except Exception as _tool_e:
                                        log.warning("save_memory tool failed: %s", _tool_e)
                            continue
                        if not part.text:
                            continue
                        if getattr(part, "thought", False):
                            yield ("thinking", part.text)
                        else:
                            yield ("token", part.text)
                return  # success
            except Exception as e:
                last_err = e
                es = str(e)
                if any(k in es for k in ("UNAVAILABLE", "INTERNAL", "closed")) and attempt + 1 < max_attempts:
                    backoff = 2 * (2 ** attempt)
                    log.warning(
                        "stream attempt %d/%d failed (%s); retrying in %ds",
                        attempt + 1, max_attempts, es[:60], backoff,
                    )
                    await asyncio.sleep(backoff)
                    continue
                raise
        if last_err:
            raise last_err

    async def _collect(model: str):
        full_text = ""
        full_thinking = ""
        async for ev_type, tok in _stream_with(model):
            if ev_type == "thinking":
                full_thinking += tok
                yield TurnEvent(type="thinking", data={"token": tok})
            else:
                full_text += tok
                yield TurnEvent(type="token", data={"token": tok})
        # Sentinel: yield a special event carrying totals
        yield TurnEvent(type="_totals", data={"text": full_text, "thinking": full_thinking})

    model = s.TEXT_MODEL
    full_text = ""
    full_thinking = ""
    error_msg = None
    try:
        async for ev in _collect(model):
            if ev.type == "_totals":
                full_text = ev.data["text"]
                full_thinking = ev.data["thinking"]
            else:
                yield ev
        if not full_text and s.TEXT_MODEL_FALLBACK:
            log.warning("primary %s returned empty output; falling back to %s", model, s.TEXT_MODEL_FALLBACK)
            async for ev in _collect(s.TEXT_MODEL_FALLBACK):
                if ev.type == "_totals":
                    full_text = ev.data["text"]
                    full_thinking = ev.data["thinking"]
                else:
                    yield ev
    except (genai_errors.ClientError, genai_errors.ServerError) as e:
        es = str(e)
        should_fallback = (
            ("NOT_FOUND" in es or "UNAVAILABLE" in es or "INTERNAL" in es)
            and s.TEXT_MODEL_FALLBACK
        )
        if should_fallback and not full_text:
            log.warning("primary %s failed (%s); falling back to %s", model, es[:80], s.TEXT_MODEL_FALLBACK)
            try:
                async for ev in _collect(s.TEXT_MODEL_FALLBACK):
                    if ev.type == "_totals":
                        full_text = ev.data["text"]
                        full_thinking = ev.data["thinking"]
                    else:
                        yield ev
            except Exception as ee:
                error_msg = str(ee)
        else:
            error_msg = es
    except Exception as e:
        error_msg = str(e)

    latency_ms = int((time.perf_counter() - t0) * 1000)

    if error_msg:
        log.error("chat failed: %s", error_msg)
        yield TurnEvent(type="error", data={"error": error_msg})
        _persist_turn(sid, "assistant", f"[error: {error_msg}]", [], latency_ms=latency_ms)
        return

    # Parse [N] citation markers from the response to identify which were actually used.
    used_ns = set(int(x) for x in re.findall(r'\[(\d+)\]', full_text))
    used_citations = [c for c in citations if c.get('n') in used_ns]

    asst_turn_id = _persist_turn(
        sid, "assistant", full_text, citations, thinking=full_thinking, latency_ms=latency_ms
    )
    yield TurnEvent(
        type="done",
        data={
            "session_id": sid,
            "turn_id": asst_turn_id,
            "latency_ms": latency_ms,
            "used_citations": used_citations,
        },
    )
