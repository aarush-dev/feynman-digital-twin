from __future__ import annotations

from fastapi import APIRouter, WebSocket

from app.config import get_settings
from app.live.gemini_live import handle_voice_socket

router = APIRouter()


@router.get("/info")
async def voice_info() -> dict:
    s = get_settings()
    return {
        "enabled": s.ENABLE_VOICE,
        "model": s.LIVE_AUDIO_MODEL,
        "input_sample_rate": 16000,
        "output_sample_rate": 24000,
    }


@router.websocket("/ws")
async def voice_ws(ws: WebSocket) -> None:
    await handle_voice_socket(ws)
