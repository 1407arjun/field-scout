"""Build and load per-site search indexes.

Chunks and embeddings live in the store (app/store): local files in development, Postgres in the
cloud. `load(site)` keeps one in-memory SiteIndex per site and reloads it when the site's
index_version changes (i.e. after a refresh).
"""
import json
import threading
from typing import Dict, Tuple

import numpy as np
from rank_bm25 import BM25Okapi

from . import config, encoder
from .chunk import chunk_sections
from .extract import extract_sections
from .text import tokenize


def doc_text_for_index(c: dict) -> str:
    # Heading path is prepended (twice for the leaf heading) so headings boost matching.
    return " ".join(c["heading_path"]) + " " + c["heading"] + " " + c["text"]


def chunks_for_page(html: str, url: str, site: str):
    """Extract + chunk one page. Returns (title, chunks)."""
    title, sections = extract_sections(html, url)
    chunks = chunk_sections(sections)
    for c in chunks:
        c["site"] = site
        c["page_url"] = url
    return title, chunks


def build(site: str, embed: bool = True, verbose: bool = True) -> int:
    """Re-index from a legacy local crawl (data/<site>/manifest.jsonl + pages/*.html) into the store."""
    from .store import PageUpdate, get_store
    from .extract import content_hash
    d = config.site_dir(site)
    manifest = [json.loads(l) for l in open(d / "manifest.jsonl")]
    updates = []
    for m in manifest:
        html = (d / "pages" / m["file"]).read_text(encoding="utf-8")
        title, chunks = chunks_for_page(html, m["url"], site)
        vecs = embed_texts([doc_text_for_index(c) for c in chunks]) if (embed and dense_available() and chunks) else None
        page = {"url": m["url"], "title": title, "content_hash": content_hash(html, m["url"]),
                "etag": None, "last_modified": None, "status": 200, "fetched_at": m.get("fetched_at")}
        updates.append(PageUpdate(page, chunks, vecs))
    store = get_store()
    store.apply_refresh(site, updates, [], replace_all=True)
    bump_version(site)
    n = sum(len(u.chunks) for u in updates)
    if verbose:
        print(f"{site}: {len(manifest)} pages -> {n} chunks")
    return n


def bump_version(site: str) -> None:
    """Mark the site's index as changed so every process reloads it and cached answers are bypassed."""
    import time
    from .store import get_store
    store = get_store()
    cfg = store.get_site(site) or {}
    store.mark_site(site, index_version=int(cfg.get("index_version") or 0) + 1, last_refreshed_at=time.time())
    config.invalidate_sites()
    invalidate(site)


def dense_available() -> bool:
    if config.EMBED_BACKEND == "sentence-transformers":
        try:
            import sentence_transformers  # noqa: F401
            return True
        except ImportError:
            return False
    return encoder.available()


_ST = None
_ST_LOCK = threading.Lock()


def _st_encoder():
    # Loaded once under a lock: concurrent first loads race inside torch ("Cannot copy out of meta tensor").
    global _ST
    if _ST is None:
        with _ST_LOCK:
            if _ST is None:
                from sentence_transformers import SentenceTransformer
                _ST = SentenceTransformer(config.EMBED_MODEL)
    return _ST


def embed_texts(texts):
    texts = list(texts)
    if config.EMBED_BACKEND == "sentence-transformers":
        v = _st_encoder().encode(texts, batch_size=64, show_progress_bar=False, normalize_embeddings=True)
        return np.asarray(v, dtype=np.float32)
    return encoder.get().encode(texts)


class SiteIndex:
    def __init__(self, site: str, chunks: list, embeddings=None):
        self.site = site
        self.chunks = chunks
        self.by_id = {c["id"]: i for i, c in enumerate(chunks)}
        self.bm25 = BM25Okapi([tokenize(doc_text_for_index(c)) for c in chunks]) if chunks else None
        self.embeddings = embeddings
        self.title_tokens = [set(tokenize(c["title"])) for c in chunks]


def from_chunks(site: str, chunks: list, embeddings=None) -> SiteIndex:
    return SiteIndex(site, chunks, embeddings)


_LOADED: Dict[str, Tuple[int, SiteIndex]] = {}
_load_lock = threading.Lock()


def invalidate(site: str = None) -> None:
    with _load_lock:
        if site is None:
            _LOADED.clear()
        else:
            _LOADED.pop(site, None)


def load(site: str) -> SiteIndex:
    """In-memory index for a site, reloaded from the store when its index_version changes."""
    from .store import get_store
    version = int((config.load_sites().get(site) or {}).get("index_version") or 0)
    with _load_lock:
        hit = _LOADED.get(site)
        if hit and hit[0] == version:
            return hit[1]
    chunks, emb = get_store().get_index_data(site)
    # Drop repeated boilerplate sections (same heading + text on many pages), keeping embeddings aligned.
    seen, keep = set(), []
    for i, c in enumerate(chunks):
        key = (c["heading"], c["text"][:200])
        if key in seen:
            continue
        seen.add(key)
        keep.append(i)
    chunks = [chunks[i] for i in keep]
    if emb is not None:
        emb = emb[keep] if dense_available() else None
    idx = SiteIndex(site, chunks, emb)
    with _load_lock:
        _LOADED[site] = (version, idx)
    return idx
