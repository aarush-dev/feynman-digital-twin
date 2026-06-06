"""Evaluate retrieval recall against a small held-out test set.

For each (query, expected_source_id) pair, retrieve top-K chunks and check
whether ANY of them belongs to the expected source. Reports per-query hit
status, overall Recall@K and MRR.

Usage:
    APP_ENV=testing python -m scripts.eval_rag
"""

from __future__ import annotations

from app.config import get_settings
from app.deps import init_storage
from app.rag.retrieve import retrieve

# (query, expected_source_id_prefix). Expected_source_id_prefix means "any chunk
# whose source_id startswith this string counts as a hit". This lets us tolerate
# the natural source-level granularity (one query → multiple possible sources).
TESTSET: list[tuple[str, list[str]]] = [
    ("what is the principle of least action?", ["nobel-lecture-1965", "feynman-lectures-vol1", "messenger-lectures-cornell-1964"]),
    ("describe path integrals over all possible histories", ["nobel-lecture-1965", "messenger-lectures-cornell-1964"]),
    ("how did the Challenger O-rings fail?", ["rogers-appendix-f-1986"]),
    ("what was wrong with NASA's safety culture before Challenger?", ["rogers-appendix-f-1986"]),
    ("explain what an atom is in simple terms", ["feynman-lectures-vol1", "messenger-lectures-cornell-1964"]),
    ("why are mirrors confusing about left and right?", ["fun-to-imagine-bbc-1983", "feynman-lectures-vol1"]),
    ("how do rubber bands work?", ["fun-to-imagine-bbc-1983"]),
    ("what makes magnets attract?", ["fun-to-imagine-bbc-1983"]),
    ("describe quantum electrodynamics", ["nobel-lecture-1965"]),
    ("what is the second law of thermodynamics?", ["messenger-lectures-cornell-1964", "feynman-lectures-vol1"]),
    ("how do you think about science vs cargo cult science?", ["cargo-cult-science-1974"]),
    ("when you took the world from another point of view", ["take-the-world-from-another-point-of-view-1972"]),
]


def main() -> None:
    init_storage(get_settings())
    hits = 0
    mrr_sum = 0.0
    print(f"{'Q':4s} {'Hit?':5s} {'Rank':5s}  Query")
    for i, (q, expected) in enumerate(TESTSET, 1):
        results = retrieve(q, top_k=8)
        rank = 0
        for j, r in enumerate(results, 1):
            sid = r.metadata.get("source_id", "")
            if any(sid.startswith(e) for e in expected):
                rank = j
                break
        ok = rank > 0
        if ok:
            hits += 1
            mrr_sum += 1.0 / rank
        print(f"Q{i:02d}  {'✓' if ok else '✗':5s} {rank if ok else '-':5}  {q}")
    n = len(TESTSET)
    print()
    print(f"Recall@8: {hits}/{n} = {hits/n:.2%}")
    print(f"MRR     : {mrr_sum/n:.3f}")


if __name__ == "__main__":
    main()
