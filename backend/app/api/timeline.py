from __future__ import annotations

import json

from fastapi import APIRouter
from sqlmodel import Session, select

from app.deps import get_engine
from app.memory.models import Chunk as ChunkRow
from app.persona.feynman import list_eras

router = APIRouter()


@router.get("")
async def get_timeline() -> dict:
    """Return the era definitions plus a source_count per era so the frontend
    can show how much corpus we have for each period."""
    eras = list_eras()

    # Count chunks per era (chunks have metadata_json.era).
    counts: dict[str, int] = {}
    with Session(get_engine()) as s:
        rows = s.exec(select(ChunkRow.metadata_json)).all()
    for raw in rows:
        try:
            era = json.loads(raw).get("era")
            if era:
                counts[era] = counts.get(era, 0) + 1
        except Exception:
            continue

    total_count = sum(counts.values())

    return {
        "eras": [
            {
                "era_id": e.era_id,
                "label": e.label,
                "start_year": e.start_year,
                "end_year": e.end_year,
                "persona_block": e.persona_block,
                "source_count": total_count if e.era_id == "default" else counts.get(e.era_id, 0),
            }
            for e in eras
        ]
    }
