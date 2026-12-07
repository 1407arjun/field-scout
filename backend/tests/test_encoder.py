"""The ONNX encoder must produce the same vectors as the sentence-transformers pipeline the stored
embeddings were built with. Skipped when the pinned model isn't cached (no download in tests)."""
import numpy as np
import pytest

from app import encoder

MODEL = encoder.cache_dir() / encoder.REVISION / "onnx" / "model.onnx"
pytestmark = pytest.mark.skipif(not (encoder.available() and MODEL.exists()),
                                reason="onnxruntime or the cached MiniLM ONNX model is missing")

TEXTS = ["Username", "Project name must be unique on PyPI and may contain letters, digits, '-', '_' and '.'",
         "Repository visibility: public repositories are visible to everyone. " * 40]   # > 256 tokens: truncated


def test_vectors_are_unit_length_and_384_dims():
    v = encoder.get().encode(TEXTS)
    assert v.shape == (3, 384) and v.dtype == np.float32
    assert np.allclose(np.linalg.norm(v, axis=1), 1.0, atol=1e-5)


def test_matches_sentence_transformers():
    st = pytest.importorskip("sentence_transformers")
    ref = st.SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2").encode(TEXTS, normalize_embeddings=True)
    cos = (encoder.get().encode(TEXTS) * ref).sum(axis=1)
    assert cos.min() > 0.9999, cos


def test_similar_texts_score_higher():
    a, b, c = encoder.get().encode(["account username", "user name for login", "upload a zip archive"])
    assert a @ b > a @ c
