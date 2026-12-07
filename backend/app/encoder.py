"""Sentence embeddings for semantic search: all-MiniLM-L6-v2 run with ONNX Runtime (no torch).

The same model the indexes were built with (sentence-transformers/all-MiniLM-L6-v2), exported to ONNX
by its authors. Encoding = tokenizer.json -> ONNX transformer -> mean pooling over real tokens -> L2
normalize, which is exactly what sentence-transformers does for this model, so vectors match the
stored embeddings (checked by tests/test_encoder.py).

Why not torch: the serverless deploy (Vercel) caps the function bundle at 500 MB; torch alone is
~370 MB+. onnxruntime + tokenizers are ~60 MB, and the 90 MB model is downloaded once per instance
into a cache dir (/tmp on Vercel), pinned to a revision and checked against a SHA-256.

Set EMBED_BACKEND=sentence-transformers to use the original torch pipeline instead.
"""
import hashlib
import os
import tempfile
import threading
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

REPO = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
FILES: Dict[str, Optional[str]] = {   # path in the repo -> sha256
    "onnx/model.onnx": "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
}
MAX_SEQ_LENGTH = 256   # sentence-transformers' setting for this model (longer input is truncated)
BATCH_SIZE = 64


def available() -> bool:
    try:
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
        return True
    except ImportError:
        return False


def cache_dir() -> Path:
    if os.getenv("EMBED_CACHE_DIR"):
        return Path(os.environ["EMBED_CACHE_DIR"])
    if os.getenv("VERCEL"):   # only /tmp is writable on Vercel
        return Path(tempfile.gettempdir()) / "fieldscout-models"
    return Path.home() / ".cache" / "fieldscout-models"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def model_file(name: str) -> Path:
    """Local path of a pinned model file, downloading and verifying it on first use."""
    import httpx
    dest = cache_dir() / REVISION / name
    expected = FILES[name]
    if dest.exists() and (expected is None or _sha256(dest) == expected):
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}"
    fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".part")
    try:
        with os.fdopen(fd, "wb") as out, httpx.stream("GET", url, follow_redirects=True, timeout=120) as r:
            r.raise_for_status()
            for block in r.iter_bytes(1 << 20):
                out.write(block)
        if expected and _sha256(Path(tmp)) != expected:
            raise RuntimeError(f"checksum mismatch for {name} from {url}")
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return dest


class OnnxEncoder:
    def __init__(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.tok = Tokenizer.from_file(str(model_file("tokenizer.json")))
        self.tok.enable_truncation(max_length=MAX_SEQ_LENGTH)
        self.tok.enable_padding(pad_id=0, pad_token="[PAD]")
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.session = ort.InferenceSession(str(model_file("onnx/model.onnx")), opts,
                                            providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}

    def encode(self, texts: List[str]) -> np.ndarray:
        out = []
        for start in range(0, len(texts), BATCH_SIZE):
            enc = self.tok.encode_batch(texts[start:start + BATCH_SIZE])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            hidden = self.session.run(None, feed)[0]              # (batch, tokens, 384)
            m = mask[..., None].astype(np.float32)
            pooled = (hidden * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None)
            out.append(pooled / np.clip(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12, None))
        return np.vstack(out).astype(np.float32) if out else np.zeros((0, 384), np.float32)


_ENCODER = None
_LOCK = threading.Lock()


def get() -> OnnxEncoder:
    global _ENCODER
    if _ENCODER is None:
        with _LOCK:
            if _ENCODER is None:
                _ENCODER = OnnxEncoder()
    return _ENCODER
