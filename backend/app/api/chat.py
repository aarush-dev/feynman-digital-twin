from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlmodel import Session, select

from app.agent.loop import run_chat_turn
from app.deps import get_engine
from app.memory.models import SessionRow, Turn, User

log = logging.getLogger(__name__)
router = APIRouter()


class ChatRequest(BaseModel):
    user_id: str
    session_id: str | None = None
    message: str
    era: str = "default"


@router.post("")
async def chat(req: ChatRequest):
    async def _gen():
        try:
            async for ev in run_chat_turn(
                user_id=req.user_id,
                session_id=req.session_id,
                message=req.message,
                era=req.era,
            ):
                line = json.dumps({"type": ev.type, **ev.data})
                yield f"data: {line}\n\n".encode()
        except Exception as e:
            log.exception("chat stream failed: %s", e)
            err = json.dumps({"type": "error", "error": str(e)})
            yield f"data: {err}\n\n".encode()

    return StreamingResponse(_gen(), media_type="text/event-stream")


@router.post("/end-session/{session_id}")
async def end_session(session_id: str) -> dict:
    """End a session and run long-term memory extraction."""
    from app.memory.extractor import extract_and_write

    result = await extract_and_write(session_id)
    return {"status": "ok", "session_id": session_id, **result}


@router.get("/sessions/{user_id}")
async def list_sessions(user_id: str) -> dict:
    """Return all sessions for a user, newest first."""
    with Session(get_engine()) as s:
        if not s.get(User, user_id):
            raise HTTPException(status_code=404, detail="user not found")
        rows = s.exec(
            select(SessionRow)
            .where(SessionRow.user_id == user_id)
            .order_by(SessionRow.started_at.desc())
        ).all()
    return {
        "sessions": [
            {
                "id": r.id,
                "era": r.era,
                "turn_count": r.turn_count,
                "started_at": r.started_at.isoformat(),
                "ended_at": r.ended_at.isoformat() if r.ended_at else None,
                "rolling_summary": r.rolling_summary or "",
            }
            for r in rows
        ]
    }


@router.get("/session/{session_id}/turns")
async def get_session_turns(session_id: str) -> dict:
    """Return all turns for a session in chronological order."""
    with Session(get_engine()) as s:
        if not s.get(SessionRow, session_id):
            raise HTTPException(status_code=404, detail="session not found")
        turns = s.exec(
            select(Turn)
            .where(Turn.session_id == session_id)
            .where(Turn.role != "system")
            .order_by(Turn.ts)
        ).all()
    return {
        "turns": [
            {
                "id": t.id,
                "role": t.role,
                "content": t.content,
                "thinking": t.thinking,
                "citations": json.loads(t.citations_json),
                "ts": t.ts.isoformat(),
            }
            for t in turns
        ]
    }
