from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException
from sqlmodel import Session

from app.deps import get_engine
from app.memory.models import Turn

router = APIRouter()


@router.get("/{turn_id}")
async def get_citations(turn_id: str) -> dict:
    with Session(get_engine()) as s:
        row = s.get(Turn, turn_id)
        if row is None:
            raise HTTPException(404, "turn not found")
        try:
            citations = json.loads(row.citations_json or "[]")
        except Exception:
            citations = []
    return {"turn_id": turn_id, "citations": citations}
