"""File-backed store for local development and tests (no database needed).

Layout under DATA_DIR:
  sites.json                 site configs (seeded from app/sites.yaml on first use)
  <site>/pages.json          url -> page metadata
  <site>/chunks.jsonl        chunks (each has page_url)
  <site>/embeddings.npy      aligned with chunks.jsonl
  jobs.json                  refresh job history
  help_cache.jsonl           cached answers ({"key", "site", "resp"})
"""
import json
import threading
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import yaml

from .base import EDITABLE_SITE_FIELDS, PageUpdate, Store, normalize_site, now


class FileStore(Store):
    def __init__(self, data_dir: Path, seed_yaml: Optional[Path] = None):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.seed_yaml = seed_yaml
        self._lock = threading.RLock()

    # ---------------------------------------------------------------- helpers
    def _read_json(self, path: Path, default):
        try:
            return json.loads(path.read_text())
        except (FileNotFoundError, ValueError):
            return default

    def _write_json(self, path: Path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        tmp.replace(path)  # atomic on POSIX

    # ---------------------------------------------------------------- sites
    def _sites_path(self):
        return self.dir / "sites.json"

    def list_sites(self) -> Dict[str, dict]:
        with self._lock:
            p = self._sites_path()
            if not p.exists():
                seeded = {}
                if self.seed_yaml and Path(self.seed_yaml).exists():
                    raw = yaml.safe_load(open(self.seed_yaml)).get("sites", {})
                    seeded = {k: normalize_site({**v, "updated_at": None}) for k, v in raw.items()}  # seeding is not an admin edit
                self._write_json(p, seeded)
            return {k: normalize_site(v) for k, v in self._read_json(p, {}).items()}

    def save_site(self, key: str, cfg: dict) -> None:
        with self._lock:
            sites = self.list_sites()
            cur = sites.get(key, normalize_site({}))
            cur.update({k: cfg[k] for k in EDITABLE_SITE_FIELDS if k in cfg})
            cur["updated_at"] = now()
            sites[key] = normalize_site(cur)
            self._write_json(self._sites_path(), sites)

    def mark_site(self, key: str, **fields) -> None:
        with self._lock:
            sites = self.list_sites()
            if key in sites:
                sites[key].update(fields)
                self._write_json(self._sites_path(), sites)

    def delete_site(self, key: str) -> None:
        import shutil
        with self._lock:
            sites = self.list_sites()
            sites.pop(key, None)
            self._write_json(self._sites_path(), sites)
            for name in ("pages.json", "chunks.jsonl", "embeddings.npy"):
                (self.dir / key / name).unlink(missing_ok=True)
            self.cache_clear(key)
            jobs = [j for j in self._jobs() if j["site_key"] != key]
            self._write_json(self.dir / "jobs.json", jobs)
            d = self.dir / key
            if d.exists() and not any(d.iterdir()):
                shutil.rmtree(d)

    # ---------------------------------------------------------------- pages + chunks
    def get_pages(self, site: str) -> Dict[str, dict]:
        with self._lock:
            path = self.dir / site / "pages.json"
            if not path.exists():
                self._bootstrap_pages(site)
            return self._read_json(path, {})

    def _bootstrap_pages(self, site: str):
        """Build pages.json from a legacy crawl (manifest.jsonl + pages/*.html) if present."""
        d = self.dir / site
        manifest = d / "manifest.jsonl"
        if not manifest.exists():
            return
        pages = {}
        for line in open(manifest):
            m = json.loads(line)
            html_path = d / "pages" / m["file"]
            if not html_path.exists():
                continue
            html = html_path.read_text(encoding="utf-8")
            from ..extract import content_hash, extract_sections
            title, _ = extract_sections(html, m["url"])
            pages[m["url"]] = {"url": m["url"], "title": title, "content_hash": content_hash(html, m["url"]),
                               "etag": None, "last_modified": None, "status": 200, "fetched_at": m.get("fetched_at"),
                               "links": None}
        self._write_json(d / "pages.json", pages)
        crawled = [p["fetched_at"] for p in pages.values() if p.get("fetched_at")]
        if crawled and not (self.list_sites().get(site) or {}).get("last_refreshed_at"):
            self.mark_site(site, last_refreshed_at=max(crawled))

    def get_index_data(self, site: str):
        d = self.dir / site
        path = d / "chunks.jsonl"
        if not path.exists():
            return [], None
        chunks = [json.loads(l) for l in open(path)]
        for c in chunks:
            c.setdefault("page_url", c.get("url"))
        emb = None
        if (d / "embeddings.npy").exists():
            emb = np.load(d / "embeddings.npy")
            if emb.shape[0] != len(chunks):
                emb = None
        return chunks, emb

    def apply_refresh(self, site: str, updates: List[PageUpdate], removed_urls: List[str],
                      replace_all: bool = False) -> None:
        with self._lock:
            d = self.dir / site
            d.mkdir(parents=True, exist_ok=True)
            pages = {} if replace_all else dict(self.get_pages(site))
            chunks, emb = self.get_index_data(site)
            if replace_all:
                chunks, emb = [], None
            drop = set(removed_urls) | {u.page["url"] for u in updates if u.chunks is not None}
            keep_idx = [i for i, c in enumerate(chunks) if c["page_url"] not in drop]
            new_chunks = [chunks[i] for i in keep_idx]
            # Vectors survive only if every kept chunk and every new chunk has one.
            have_vectors = (emb is not None or not keep_idx) and all(
                u.vectors is not None and len(u.vectors) == len(u.chunks) for u in updates if u.chunks)
            vec_parts = [emb[keep_idx]] if (have_vectors and keep_idx) else []
            for u in updates:
                pages[u.page["url"]] = u.page
                if u.chunks:
                    new_chunks.extend(u.chunks)
                    if have_vectors:
                        vec_parts.append(u.vectors)
            for url in removed_urls:
                pages.pop(url, None)

            with open(d / "chunks.jsonl.tmp", "w") as f:
                for c in new_chunks:
                    f.write(json.dumps(c) + "\n")
            (d / "chunks.jsonl.tmp").replace(d / "chunks.jsonl")
            if have_vectors and vec_parts:
                np.save(d / "embeddings.tmp.npy", np.vstack(vec_parts).astype(np.float32))
                (d / "embeddings.tmp.npy").replace(d / "embeddings.npy")
            else:
                (d / "embeddings.npy").unlink(missing_ok=True)
            self._write_json(d / "pages.json", pages)

    # ---------------------------------------------------------------- jobs
    def _jobs(self) -> List[dict]:
        return self._read_json(self.dir / "jobs.json", [])

    def create_job(self, site: str, kind: str, triggered_by: str = "admin") -> int:
        with self._lock:
            jobs = self._jobs()
            jid = max((j["id"] for j in jobs), default=0) + 1
            jobs.append({"id": jid, "site_key": site, "kind": kind, "status": "queued", "triggered_by": triggered_by,
                         "created_at": now(), "started_at": None, "finished_at": None, "pages_new": 0,
                         "pages_changed": 0, "pages_unchanged": 0, "pages_removed": 0, "chunks_total": None,
                         "error": None, "log": ""})
            self._write_json(self.dir / "jobs.json", jobs[-500:])
            return jid

    def update_job(self, job_id: int, **fields) -> None:
        with self._lock:
            jobs = self._jobs()
            for j in jobs:
                if j["id"] == job_id:
                    j.update(fields)
            self._write_json(self.dir / "jobs.json", jobs)

    def append_job_log(self, job_id: int, line: str) -> None:
        with self._lock:
            jobs = self._jobs()
            for j in jobs:
                if j["id"] == job_id:
                    j["log"] = ((j.get("log") or "") + line + "\n")[-20000:]
            self._write_json(self.dir / "jobs.json", jobs)

    def get_job(self, job_id: int) -> Optional[dict]:
        return next((j for j in self._jobs() if j["id"] == job_id), None)

    def list_jobs(self, site: Optional[str] = None, limit: int = 20) -> List[dict]:
        jobs = [j for j in self._jobs() if site is None or j["site_key"] == site]
        return sorted(jobs, key=lambda j: j["id"], reverse=True)[:limit]

    def fail_unfinished_jobs(self, reason: str) -> int:
        with self._lock:
            jobs, n = self._jobs(), 0
            for j in jobs:
                if j["status"] in ("queued", "running"):
                    j.update(status="failed", error=reason, finished_at=now())
                    n += 1
            if n:
                self._write_json(self.dir / "jobs.json", jobs)
            return n

    # ---------------------------------------------------------------- cache
    def _cache_path(self):
        return self.dir / "help_cache.jsonl"

    def _cache_rows(self):
        rows = {}
        p = self._cache_path()
        if p.exists():
            for line in open(p):
                try:
                    r = json.loads(line)
                    rows[r["key"]] = r
                except (ValueError, KeyError):
                    continue
        return rows

    def cache_get(self, key: str) -> Optional[dict]:
        r = self._cache_rows().get(key)
        return r["resp"] if r else None

    def cache_put(self, key: str, site: Optional[str], resp: dict) -> None:
        with self._lock, open(self._cache_path(), "a") as f:
            f.write(json.dumps({"key": key, "site": site, "resp": resp}) + "\n")

    def cache_clear(self, site: Optional[str] = None) -> None:
        with self._lock:
            if site is None:
                self._cache_path().unlink(missing_ok=True)
                return
            rows = [r for r in self._cache_rows().values() if r.get("site", (r.get("resp") or {}).get("site")) != site]
            with open(self._cache_path(), "w") as f:
                for r in rows:
                    f.write(json.dumps(r) + "\n")
