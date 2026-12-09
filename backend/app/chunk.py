"""Heading-aware chunking.

A chunk never crosses a section boundary. Long sections are split into
~MAX_WORDS windows of whole paragraphs with one paragraph of overlap.
Chunk ids are stable across re-indexing: hash(url#anchor) + ordinal. When several sections on a page share an
anchor (often none), the second and later ones hash url#anchor~k instead, so every id is unique.
"""
import hashlib

MAX_WORDS = 300
MIN_WORDS = 25


def _cid(url: str, anchor: str, n: int, repeat: int = 0) -> str:
    key = f"{url}#{anchor}" + (f"~{repeat}" if repeat else "")
    return hashlib.sha1(key.encode()).hexdigest()[:10] + f"-{n}"


def chunk_sections(sections, max_words: int = MAX_WORDS):
    chunks = []
    pending = None  # tiny section waiting to be merged into the next one with the same parent
    seen = {}  # (url, anchor) -> sections seen so far, to keep ids unique
    for sec in sections:
        repeat = seen.get((sec["url"], sec["anchor"]), 0)
        seen[(sec["url"], sec["anchor"])] = repeat + 1
        paras = sec["paragraphs"]
        windows, cur, cur_words = [], [], 0
        for p in paras:
            w = len(p.split())
            if cur and cur_words + w > max_words:
                windows.append(cur)
                cur = [cur[-1]] if len(cur[-1].split()) < max_words // 3 else []
                cur_words = sum(len(x.split()) for x in cur)
            cur.append(p)
            cur_words += w
        if cur:
            windows.append(cur)
        for n, win in enumerate(windows):
            text = "\n".join(win)
            chunks.append({
                "id": _cid(sec["url"], sec["anchor"], n, repeat),
                "url": sec["url"],
                "anchor": sec["anchor"],
                "link": sec["url"] + (f"#{sec['anchor']}" if sec["anchor"] else ""),
                "title": sec["title"],
                "heading_path": sec["heading_path"],
                "heading": sec["heading_path"][-1] if sec["heading_path"] else sec["title"],
                "text": text,
                "n_words": len(text.split()),
            })
    # Drop near-empty chunks (e.g. stray "Note" boxes) unless they are the only content of a page.
    return [c for c in chunks if c["n_words"] >= 5]
