from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import chat, citations, memory, timeline, voice
from app.config import get_settings
from app.deps import init_storage


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_storage(settings)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Feynman Digital Twin",
        version="0.1.0",
        description=f"Profile: {settings.APP_ENV}. Text model: {settings.TEXT_MODEL}.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(chat.router, prefix="/api/chat", tags=["chat"])
    app.include_router(voice.router, prefix="/api/voice", tags=["voice"])
    app.include_router(memory.router, prefix="/api/memory", tags=["memory"])
    app.include_router(timeline.router, prefix="/api/timeline", tags=["timeline"])
    app.include_router(citations.router, prefix="/api/citations", tags=["citations"])

    @app.get("/api/health")
    async def health() -> dict:
        return {
            "status": "ok",
            "profile": settings.APP_ENV,
            "text_model": settings.TEXT_MODEL,
            "live_audio_model": settings.LIVE_AUDIO_MODEL,
            "embedding_model": settings.EMBEDDING_MODEL,
        }

    return app


app = create_app()
