"""Shared helpers for eval scripts (puts backend/ on sys.path)."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "backend"))

from app import config, index, retrieve  # noqa: E402

FIELDS = HERE / "fields.jsonl"
LABELS = HERE / "labels.jsonl"
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)

METHODS = ("bm25", "dense", "rrf", "hybrid")


def read_jsonl(p):
    p = Path(p)
    return [json.loads(l) for l in open(p)] if p.exists() else []


def write_jsonl(p, rows):
    with open(p, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def load_fields(site=None):
    rows = read_jsonl(FIELDS)
    return [r for r in rows if site is None or r["site"] == site]


def load_labels():
    return {r["field_id"]: r for r in read_jsonl(LABELS)}


def site_thresholds(site):
    return config.load_sites()[site].get("thresholds")


def pool_candidates(idx, field, depth=10):
    """Union of top-`depth` results across methods and query variants (TREC-style pooling)."""
    seen, out = set(), []
    for use_ctx in (True, False):
        for m in METHODS:
            res = retrieve.search(idx, field, method=m, k=depth, use_context=use_ctx)
            if res.method != m:
                continue  # dense unavailable
            for h in res.hits:
                if h.chunk["id"] not in seen:
                    seen.add(h.chunk["id"])
                    out.append(h.chunk)
    return out
