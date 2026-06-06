"""Embedding via google-genai with a disk-backed cache.

The cache key is (model, hash(text)). This makes repeated ingest runs cheap and
makes the eval harness deterministic when LLM_REPLAY_CACHE is enabled.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Iterable

import diskcache
from google import genai
from google.genai import types as genai_types
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config import get_settings

_cache: diskcache.Cache | None = None


def _get_cache() -> diskcache.Cache:
    global _cache
    if _cache is None:
        s = get_settings()
        path = s.resolve_path(s.EMBED_CACHE_PATH)
        path.mkdir(parents=True, exist_ok=True)
        _cache = diskcache.Cache(str(path), size_limit=int(2e9))
    return _cache


def _new_client() -> genai.Client:
    s = get_settings()
    if not s.GOOGLE_API_KEY:
        raise RuntimeError("GOOGLE_API_KEY is not set in the active .env profile")
    # Per-call client + SDK retries disabled (attempts=1). The SDK's internal
    # retry mixes sync httpx and async aiohttp clients, leaving the httpx pool
    # in a "closed" state after a 5xx; we do our own retries via tenacity with a
    # fresh client per attempt.
    return genai.Client(
        api_key=s.GOOGLE_API_KEY,
        http_options=genai_types.HttpOptions(
            retry_options=genai_types.HttpRetryOptions(attempts=1),
        ),
    )


def _key(text: str, model: str, task_type: str) -> str:
    h = hashlib.sha256(f"{model}|{task_type}|{text}".encode()).hexdigest()
    return f"emb:{h}"


@retry(stop=stop_after_attempt(5), wait=wait_exponential(multiplier=1, min=1, max=20))
def _embed_one(text: str, model: str, task_type: str) -> list[float]:
    # Fresh client per attempt so a retry never reuses an httpx client that
    # entered a "closed" state after a prior error. Bind to a local —
    # genai.Client.__del__ closes its httpx client on GC.
    client = _new_client()
    config = genai_types.EmbedContentConfig(task_type=task_type) if task_type else None
    res = client.models.embed_content(model=model, contents=text, config=config)
    _ = client  # keep alive (paranoia: ensure no early GC)
    embs = res.embeddings
    if not embs:
        raise RuntimeError("empty embedding response")
    values = list(embs[0].values)
    return values


def embed_texts(
    texts: Iterable[str],
    task_type: str = "RETRIEVAL_DOCUMENT",
    model: str | None = None,
    use_cache: bool | None = None,
) -> list[list[float]]:
    s = get_settings()
    model = model or s.EMBEDDING_MODEL
    use_cache = s.EMBED_CACHE if use_cache is None else use_cache
    cache = _get_cache() if use_cache else None

    out: list[list[float]] = []
    for text in texts:
        if cache is not None:
            k = _key(text, model, task_type)
            cached = cache.get(k)
            if cached is not None:
                out.append(cached)
                continue
        vec = _embed_one(text, model, task_type)
        out.append(vec)
        if cache is not None:
            cache.set(_key(text, model, task_type), vec)
        # be polite with the API
        time.sleep(0.02)
    return out


def embed_query(text: str, model: str | None = None) -> list[float]:
    return embed_texts([text], task_type="RETRIEVAL_QUERY", model=model)[0]
