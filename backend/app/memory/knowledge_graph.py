"""Knowledge graph extraction: cluster corpus embeddings into topic nodes.

Provides a "Feynman's knowledge map" layer for the memory dashboard,
showing how the ingested corpus organizes into topics.
"""

from __future__ import annotations

import logging
import time
from functools import lru_cache

import numpy as np
from sqlmodel import Session, select

from app.config import get_settings
from app.deps import get_collection, get_engine
from app.memory.models import Chunk as ChunkRow

log = logging.getLogger(__name__)

# Cache the knowledge clusters — they only change after re-ingest
_cluster_cache: dict[str, tuple[float, list[dict]]] = {}
_CLUSTER_TTL_SEC = 600.0  # 10 minutes


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, list):
        return value
    return [value]


def _top_terms(texts: list[str], n: int = 5) -> str:
    """Extract the most frequent meaningful words from a list of texts to label a cluster."""
    from collections import Counter
    import re

    stopwords = {
        "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would", "could",
        "should", "may", "might", "can", "shall", "to", "of", "in", "for",
        "on", "with", "at", "by", "from", "as", "into", "about", "like",
        "through", "after", "over", "between", "out", "up", "down", "off",
        "than", "too", "very", "just", "but", "and", "or", "if", "not",
        "no", "so", "it", "its", "this", "that", "these", "those", "we",
        "they", "them", "their", "our", "my", "your", "he", "she", "him",
        "her", "i", "me", "you", "what", "which", "who", "whom", "when",
        "where", "how", "all", "each", "every", "both", "few", "more",
        "some", "any", "most", "other", "new", "old", "one", "two",
        "way", "also", "then", "there", "here", "only", "same", "such",
        "now", "well", "know", "think", "see", "get", "make", "go",
        "come", "take", "give", "say", "tell", "s", "t", "m", "re",
        "ve", "ll", "d", "don", "doesn", "didn", "won", "wouldn",
    }

    word_counts: Counter[str] = Counter()
    for text in texts:
        words = re.findall(r"[a-z]{3,}", text.lower())
        for w in words:
            if w not in stopwords:
                word_counts[w] += 1

    top = word_counts.most_common(n)
    return ", ".join(w for w, _ in top) if top else "misc"


def extract_knowledge_clusters(n_clusters: int = 25) -> list[dict]:
    """Cluster corpus embeddings and return topic nodes with 2D coordinates.

    Returns a list of dicts:
        {id, label, x, y, category: "knowledge", chunk_count, sample_text}
    """
    cache_key = "global"
    now = time.time()
    cached = _cluster_cache.get(cache_key)
    if cached and (now - cached[0]) < _CLUSTER_TTL_SEC:
        return cached[1]

    coll = get_collection("corpus")
    try:
        count = coll.count()
    except Exception:
        count = 0

    if count < n_clusters:
        log.info("Not enough corpus chunks (%d) for %d clusters", count, n_clusters)
        return []

    # Fetch all embeddings from Chroma
    try:
        got = coll.get(include=["embeddings", "documents", "metadatas"])
    except Exception as e:
        log.warning("Failed to get corpus embeddings: %s", e)
        return []

    ids = _as_list(got.get("ids"))
    embeddings = _as_list(got.get("embeddings"))
    documents = _as_list(got.get("documents"))
    metadatas = _as_list(got.get("metadatas"))

    if not ids or not embeddings or len(ids) != len(embeddings):
        return []

    vec = np.array(embeddings, dtype=np.float32)
    actual_clusters = min(n_clusters, len(ids) - 1)

    try:
        from sklearn.cluster import MiniBatchKMeans
        from sklearn.decomposition import PCA

        kmeans = MiniBatchKMeans(n_clusters=actual_clusters, random_state=42, batch_size=100)
        labels = kmeans.fit_predict(vec)
        centroids = kmeans.cluster_centers_

        # Project centroids to 2D
        if actual_clusters >= 2:
            coords = PCA(n_components=2).fit_transform(centroids)
        else:
            coords = np.zeros((actual_clusters, 2))

    except Exception as e:
        log.warning("Clustering failed: %s", e)
        return []

    # Build cluster nodes with labels
    out: list[dict] = []
    for cluster_idx in range(actual_clusters):
        member_indices = [i for i, l in enumerate(labels) if l == cluster_idx]
        if not member_indices:
            continue

        member_texts = [documents[i] for i in member_indices if i < len(documents)]
        member_metas = [metadatas[i] for i in member_indices if i < len(metadatas)]

        # Generate label from most common source document title
        titles = [m.get("title", "") for m in member_metas if isinstance(m, dict)]
        common_title = max(set(titles), key=titles.count) if titles else ""
        label = common_title if common_title else _top_terms(member_texts, n=4)

        sample = member_texts[0][:200] if member_texts else ""

        out.append({
            "id": f"knowledge_cluster_{cluster_idx}",
            "label": label,
            "x": float(coords[cluster_idx, 0]),
            "y": float(coords[cluster_idx, 1]),
            "category": "knowledge",
            "chunk_count": len(member_indices),
            "sample_text": sample,
            "source_title": common_title,
        })

    _cluster_cache[cache_key] = (now, out)
    log.info("Extracted %d knowledge clusters from %d corpus chunks", len(out), len(ids))
    return out
