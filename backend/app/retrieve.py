"""Field context -> query -> ranked documentation chunks (+ "not found" gate).

Methods: "bm25", "dense", "hybrid" (weighted linear fusion of normalized scores),
"rrf" (reciprocal rank fusion; kept for comparison).
"""
from dataclasses import dataclass, field as dc_field
from typing import Dict, List, Optional

import numpy as np

from . import config
from .index import SiteIndex, dense_available, embed_texts
from .text import split_identifier, tokenize

FIELD_KEYS = ("label", "placeholder", "name", "id", "type", "describedby", "section", "page_title")


@dataclass
class Query:
    tokens: List[str]        # weighted bag of words for BM25 (repetition = weight)
    label_tokens: List[str]  # used for the coverage check in the not-found gate
    text: str                # natural-language form for dense retrieval


def build_query(f: Dict[str, str], use_context: bool = True) -> Query:
    """Turn extracted field context into a retrieval query.

    label x2, describedby/placeholder x1, name/id tokens x1 (deduplicated against label),
    section heading and page title x1 (only when use_context=True).
    """
    f = {k: (f.get(k) or "") for k in FIELD_KEYS}
    label = tokenize(f["label"], drop_generic=True)
    ident = tokenize(split_identifier(f["name"]) + " " + split_identifier(f["id"]), drop_generic=True)
    ident = [t for t in dict.fromkeys(ident) if t not in label and not t.isdigit()]
    helper = tokenize(f["describedby"] + " " + f["placeholder"], drop_generic=True)
    toks = label * 2 + helper + ident
    text_parts = [f["label"] or " ".join(ident), f["describedby"], f["placeholder"]]
    if use_context:
        ctx = tokenize(f["section"] + " " + f["page_title"], drop_generic=True)
        toks += ctx
        text_parts += [f["section"], f["page_title"]]
    if not label:  # unlabeled field: identifier tokens act as the label
        label = ident or helper
    text = " | ".join(p for p in text_parts if p)
    return Query(tokens=toks, label_tokens=list(dict.fromkeys(label)), text=text)


@dataclass
class Hit:
    chunk: dict
    score: float
    bm25: float = 0.0
    cosine: float = 0.0
    label_coverage: float = 0.0


@dataclass
class Result:
    hits: List[Hit]
    found: bool
    reason: str
    method: str
    query: Query
    debug: Dict = dc_field(default_factory=dict)


def _bm25_scores(idx: SiteIndex, q: Query, page_title: str) -> np.ndarray:
    if not q.tokens or idx.bm25 is None:
        return np.zeros(len(idx.chunks))
    s = np.asarray(idx.bm25.get_scores(q.tokens), dtype=np.float64)
    # Small boost for docs whose page title overlaps the form page's title
    # (e.g. form "Create a New Repository" vs doc "Creating a new repository").
    pt = set(tokenize(page_title, drop_generic=True))
    if pt:
        overlap = np.array([min(len(pt & tt), 2) for tt in idx.title_tokens], dtype=np.float64)
        s = s * (1.0 + 0.1 * overlap)
    return s


def _dense_scores(idx: SiteIndex, q: Query) -> Optional[np.ndarray]:
    if idx.embeddings is None or not dense_available() or not q.text:
        return None
    qv = embed_texts([q.text])[0]
    return idx.embeddings @ qv


def _rrf(rankings: List[np.ndarray], k: int = config.RRF_K) -> np.ndarray:
    n = len(rankings[0])
    fused = np.zeros(n)
    for order in rankings:
        ranks = np.empty(n)
        ranks[order] = np.arange(1, n + 1)
        fused += 1.0 / (k + ranks)
    return fused


def label_coverage(q: Query, chunk: dict) -> float:
    if not q.label_tokens:
        return 0.0
    doc = set(tokenize(" ".join(chunk["heading_path"]) + " " + chunk["text"]))
    return sum(t in doc for t in q.label_tokens) / len(q.label_tokens)


def search(idx: SiteIndex, f: Dict[str, str], method: str = "hybrid", k: int = config.TOP_K,
           use_context: bool = True, thresholds: Optional[Dict] = None) -> Result:
    q = build_query(f, use_context=use_context)
    th = {"min_bm25": config.DEFAULT_MIN_BM25, "min_label_coverage": config.DEFAULT_MIN_LABEL_COVERAGE,
          "min_cosine": config.DEFAULT_MIN_COSINE, **(thresholds or {})}
    if not idx.chunks:
        return Result([], False, "empty index", method, q)

    bm = _bm25_scores(idx, q, f.get("page_title", ""))
    dn = _dense_scores(idx, q) if method in ("dense", "hybrid", "rrf") else None
    if method in ("dense", "hybrid", "rrf") and dn is None:
        method = "bm25"  # graceful degradation when embeddings are unavailable

    if method == "bm25":
        final = bm
    elif method == "dense":
        final = dn
    elif method == "rrf":
        final = _rrf([np.argsort(-bm, kind="stable"), np.argsort(-dn, kind="stable")])
    else:
        w = config.HYBRID_DENSE_WEIGHT
        final = (1 - w) * bm / (bm.max() + 1e-9) + w * dn

    order = np.argsort(-final, kind="stable")[:k]
    hits = [Hit(chunk=idx.chunks[i], score=float(final[i]), bm25=float(bm[i]),
                cosine=float(dn[i]) if dn is not None else 0.0,
                label_coverage=label_coverage(q, idx.chunks[i])) for i in order]

    # Not-found gate: evidence from either lexical or semantic matching must be strong enough.
    top_bm25 = float(bm.max()) if len(bm) else 0.0
    best_cov = max((h.label_coverage for h in hits), default=0.0)
    lexical_ok = top_bm25 >= th["min_bm25"] and best_cov >= th["min_label_coverage"]
    semantic_ok = dn is not None and float(dn.max()) >= th["min_cosine"]
    found = lexical_ok or semantic_ok
    reason = "ok" if found else (
        f"weak match (top_bm25={top_bm25:.1f}, label_coverage={best_cov:.2f}"
        + (f", top_cosine={float(dn.max()):.2f}" if dn is not None else "") + ")")
    return Result(hits, found, reason, method, q,
                  debug={"top_bm25": top_bm25, "best_label_coverage": best_cov,
                         "top_cosine": float(dn.max()) if dn is not None else None})
