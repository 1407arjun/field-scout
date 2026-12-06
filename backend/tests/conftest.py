import os
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def file_store(tmp_path, monkeypatch):
    """Fresh FileStore with no seed sites, installed as the global store."""
    from app import config, index
    from app.store import set_store
    from app.store.file_store import FileStore
    store = FileStore(tmp_path / "data", seed_yaml=None)
    set_store(store)
    config.invalidate_sites()
    index.invalidate()
    yield store
    set_store(None)
    config.invalidate_sites()
    index.invalidate()


@pytest.fixture
def fake_embed(monkeypatch):
    """Deterministic stand-in for the sentence encoder; records how many texts were embedded."""
    from app import index
    calls = {"texts": 0}

    def embed(texts):
        texts = list(texts)
        calls["texts"] += len(texts)
        out = np.zeros((len(texts), 8), dtype=np.float32)
        for i, t in enumerate(texts):
            out[i, hash(t) % 8] = 1.0
        return out

    monkeypatch.setattr(index, "embed_texts", embed)
    monkeypatch.setattr(index, "dense_available", lambda: True)
    return calls


def pg_dsn():
    return os.getenv("TEST_DATABASE_URL", "")
