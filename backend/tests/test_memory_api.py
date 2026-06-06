from types import SimpleNamespace

import numpy as np

from app.api import memory


class _StubCollection:
    def __init__(self, ids, embeddings):
        self._ids = ids
        self._embeddings = embeddings

    def get(self, ids, include):
        return {"ids": self._ids, "embeddings": self._embeddings}


def test_compute_umap_handles_numpy_arrays(monkeypatch):
    facts = [
        SimpleNamespace(id="f1", category="belief"),
        SimpleNamespace(id="f2", category="preference"),
    ]
    ids = np.array(["f1", "f2"])
    embeddings = np.array([[0.0, 1.0], [1.0, 0.0]], dtype=np.float32)

    monkeypatch.setattr(memory, "get_collection", lambda name: _StubCollection(ids, embeddings))

    out = memory._compute_umap("u_test", facts)

    assert [item["id"] for item in out] == ["f1", "f2"]
    assert [item["category"] for item in out] == ["belief", "preference"]
