"""Run the full ingest. Idempotent — re-runs skip already-embedded chunks.

Usage:
    APP_ENV=testing python -m scripts.ingest_all [SUBSET_PREFIX]
"""

from __future__ import annotations

import argparse

from app.config import get_settings
from app.deps import init_storage
from app.rag.bm25_index import invalidate
from app.rag.ingest import run_ingest


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument(
        "subset",
        nargs="?",
        default=None,
        help="Optional source_id prefix to limit ingest (overrides .env CORPUS_SUBSET).",
    )
    args = p.parse_args()

    s = get_settings()
    init_storage(s)
    print(f"[ingest] profile={s.APP_ENV} embedding={s.EMBEDDING_MODEL} corpus_subset={s.CORPUS_SUBSET}")

    results = run_ingest(subset=args.subset)
    total_new = sum(r.chunk_count for r in results)
    total_existing = sum(r.skipped_existing for r in results)
    print(
        f"[ingest] done — {total_new} new chunks, {total_existing} already-present, "
        f"{len(results)} sources processed"
    )
    invalidate()  # force BM25 rebuild on next retrieval


if __name__ == "__main__":
    main()
