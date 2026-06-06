from __future__ import annotations

import logging
import time

import numpy as np
from fastapi import APIRouter, Query

from app.deps import get_collection
from app.memory.knowledge_graph import extract_knowledge_clusters
from app.memory.long_term import all_facts_for_dashboard, recent_session_summaries_for_user

log = logging.getLogger(__name__)
router = APIRouter()

_umap_cache: dict[str, tuple[float, list[dict]]] = {}
_UMAP_TTL_SEC = 60.0


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _compute_umap(user_id: str, facts) -> list[dict]:
    """Project memory_facts embeddings to 2D. Cached briefly per user.

    Falls back to PCA if umap-learn isn't ready (e.g. very few points) or if
    the corpus is too small for UMAP's defaults.
    """
    ids = [f.id for f in facts]
    if not ids:
        return []

    coll = get_collection("memory_facts")
    try:
        got = coll.get(ids=ids, include=["embeddings"])
    except Exception as e:
        log.warning("memory_facts.get failed for dashboard: %s", e)
        return []

    fetched_ids = _as_list(got.get("ids"))
    embeddings = _as_list(got.get("embeddings"))
    if len(fetched_ids) != len(embeddings) or not fetched_ids:
        return []

    vec = np.array(embeddings, dtype=np.float32)
    by_id = {f.id: f for f in facts}

    n = vec.shape[0]
    if n < 2:
        coords = np.zeros((n, 2), dtype=np.float32)
    else:
        try:
            if n >= 6:
                import umap as umap_mod  # local import — heavy
                reducer = umap_mod.UMAP(
                    n_components=2,
                    n_neighbors=min(15, n - 1),
                    min_dist=0.1,
                    random_state=42,
                )
                coords = reducer.fit_transform(vec)
            else:
                from sklearn.decomposition import PCA

                coords = PCA(n_components=2).fit_transform(vec)
        except Exception as e:
            log.warning("dim reduction failed (%s); using zero coords", e)
            coords = np.zeros((n, 2), dtype=np.float32)

    out: list[dict] = []
    for cid, (x, y) in zip(fetched_ids, coords, strict=False):
        f = by_id.get(cid)
        if f is None:
            continue
        out.append({
            "id": cid,
            "x": float(x),
            "y": float(y),
            "category": f.category,
            "fact_text": f.fact_text,
            "confidence": f.confidence,
            "access_count": f.access_count,
        })
    return out


@router.get("/{user_id}")
async def get_memory(
    user_id: str,
    include_knowledge: bool = Query(False, description="Include corpus topic clusters in the graph"),
) -> dict:
    facts = all_facts_for_dashboard(user_id)

    # UMAP cache (per-user, 60s)
    cache_key = user_id
    now = time.time()
    cached = _umap_cache.get(cache_key)
    if cached and (now - cached[0]) < _UMAP_TTL_SEC:
        umap = cached[1]
    else:
        umap = _compute_umap(user_id, facts)
        _umap_cache[cache_key] = (now, umap)

    # Optionally add knowledge clusters from the corpus
    knowledge_nodes: list[dict] = []
    if include_knowledge:
        try:
            knowledge_nodes = extract_knowledge_clusters(n_clusters=25)
        except Exception as e:
            log.warning("knowledge cluster extraction failed: %s", e)

    sessions = recent_session_summaries_for_user(user_id, limit=5)

    return {
        "user_id": user_id,
        "facts": [
            {
                "id": f.id,
                "fact_text": f.fact_text,
                "category": f.category,
                "confidence": f.confidence,
                "created_at": f.created_at.isoformat(),
                "last_accessed_at": f.last_accessed_at.isoformat(),
                "access_count": f.access_count,
                "superseded_by": f.superseded_by,
            }
            for f in facts
        ],
        "session_summaries": [
            {
                "id": s.id,
                "summary": s.rolling_summary,
                "started_at": s.started_at.isoformat(),
                "era": s.era,
            }
            for s in sessions
        ],
        "umap": umap,
        "knowledge_nodes": knowledge_nodes,
    }
