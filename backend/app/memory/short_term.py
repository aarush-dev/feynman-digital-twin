"""Short-term memory: rolling buffer of recent turns + summarization of older
turns into `sessions.rolling_summary`.

The agent loop already loads `last N turns verbatim` from `turns` (see
`_load_rolling_buffer`). This module summarizes older turns when the buffer
exceeds the budget, so we keep token usage bounded while preserving context.
"""

from __future__ import annotations

import logging

from google import genai
from google.genai import types as genai_types
from sqlmodel import Session, select

from app.config import get_settings
from app.deps import get_engine
from app.memory.models import SessionRow, Turn

log = logging.getLogger(__name__)


_SUMMARY_PROMPT = (
    "Summarize the following snippet of an ongoing conversation between a user "
    "and Richard Feynman (a digital twin). Preserve: facts the user revealed "
    "about themselves, topics they care about, and any tentative conclusions "
    "the conversation reached. Output 3–5 short bullet lines. Keep it neutral; "
    "do NOT add new content."
)


def _client() -> genai.Client:
    s = get_settings()
    return genai.Client(
        api_key=s.GOOGLE_API_KEY,
        http_options=genai_types.HttpOptions(
            retry_options=genai_types.HttpRetryOptions(attempts=1),
        ),
    )


def maybe_summarize_old_turns(session_id: str) -> str | None:
    """If a session has more turns than the buffer can hold, summarize the older
    portion and prepend to `rolling_summary`. Returns the new summary if updated."""
    s = get_settings()
    engine = get_engine()
    with Session(engine) as session:
        all_turns = session.exec(
            select(Turn).where(Turn.session_id == session_id).order_by(Turn.ts)
        ).all()
        if len(all_turns) <= s.SHORT_TERM_BUFFER_TURNS:
            return None
        # Identify the batch that's about to fall out of the live buffer
        to_summarize = all_turns[: -s.SHORT_TERM_BUFFER_TURNS]
        # Only summarize if there's at least one full batch's worth
        if len(to_summarize) < s.SHORT_TERM_SUMMARY_BATCH:
            return None

        batch = to_summarize[: s.SHORT_TERM_SUMMARY_BATCH]
        transcript_lines: list[str] = []
        for t in batch:
            role = "User" if t.role == "user" else "Feynman"
            transcript_lines.append(f"{role}: {t.content}")
        transcript = "\n".join(transcript_lines)

        try:
            c = _client()
            res = c.models.generate_content(
                model=s.UTILITY_MODEL,
                contents=f"{_SUMMARY_PROMPT}\n\n---\n{transcript}\n---",
                config=genai_types.GenerateContentConfig(temperature=0.2, max_output_tokens=400),
            )
            new_summary = res.text or ""
        except Exception as e:
            log.warning("summarization failed: %s", e)
            return None

        row = session.get(SessionRow, session_id)
        if row is None:
            return None
        combined = (row.rolling_summary + "\n" + new_summary).strip() if row.rolling_summary else new_summary
        row.rolling_summary = combined
        session.commit()
        return new_summary
