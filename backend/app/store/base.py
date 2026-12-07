"""Storage interface shared by the file-based (local) and Postgres (cloud) stores.

Site config dict keys:
  name, form_domains[], seeds[], allow[], deny[], max_pages, thresholds{}, enabled,
  updated_at, last_refreshed_at, last_checked_at, last_check{}, index_version
Page dict keys (per URL):
  url, title, content_hash, etag, last_modified, status, fetched_at
Chunk dict keys: see app/chunk.py (+ page_url).
"""
import abc
import time
from typing import Dict, List, Optional, Tuple

import numpy as np

SITE_DEFAULTS = {
    "name": "", "form_domains": [], "seeds": [], "allow": [], "deny": [], "max_pages": 300,
    "thresholds": {}, "enabled": True, "updated_at": None, "last_refreshed_at": None,
    "last_checked_at": None, "last_check": None, "index_version": 0,
}
EDITABLE_SITE_FIELDS = ("name", "form_domains", "seeds", "allow", "deny", "max_pages", "thresholds", "enabled")


def now() -> float:
    return time.time()


class PageUpdate:
    """One page's new state produced by a refresh: metadata plus (optionally) replacement chunks."""

    def __init__(self, page: dict, chunks: Optional[List[dict]] = None, vectors: Optional[np.ndarray] = None):
        self.page = page
        self.chunks = chunks          # None = keep existing chunks (page unchanged, metadata only)
        self.vectors = vectors        # aligned with chunks, or None if dense retrieval is unavailable


class Store(abc.ABC):
    # ---- sites
    @abc.abstractmethod
    def list_sites(self) -> Dict[str, dict]: ...

    def get_site(self, key: str) -> Optional[dict]:
        return self.list_sites().get(key)

    @abc.abstractmethod
    def save_site(self, key: str, cfg: dict) -> None:
        """Insert or update editable fields; bumps updated_at."""

    @abc.abstractmethod
    def mark_site(self, key: str, **fields) -> None:
        """Update bookkeeping fields (last_refreshed_at, last_checked_at, last_check, index_version)."""

    @abc.abstractmethod
    def delete_site(self, key: str) -> None:
        """Remove the site and all of its pages, chunks, jobs and cached answers."""

    # ---- pages + chunks
    @abc.abstractmethod
    def get_pages(self, site: str) -> Dict[str, dict]: ...

    @abc.abstractmethod
    def get_index_data(self, site: str) -> Tuple[List[dict], Optional[np.ndarray]]:
        """All chunks for a site plus an embeddings matrix aligned with them (or None)."""

    @abc.abstractmethod
    def apply_refresh(self, site: str, updates: List[PageUpdate], removed_urls: List[str],
                      replace_all: bool = False) -> None:
        """Atomically apply page/chunk changes. replace_all=True drops every page not in `updates`."""

    def stats(self, site: str) -> dict:
        chunks, _ = self.get_index_data(site)
        return {"pages": len(self.get_pages(site)), "chunks": len(chunks)}

    # ---- refresh jobs
    @abc.abstractmethod
    def create_job(self, site: str, kind: str, triggered_by: str = "admin") -> int: ...

    @abc.abstractmethod
    def update_job(self, job_id: int, **fields) -> None: ...

    @abc.abstractmethod
    def append_job_log(self, job_id: int, line: str) -> None: ...

    @abc.abstractmethod
    def get_job(self, job_id: int) -> Optional[dict]: ...

    @abc.abstractmethod
    def list_jobs(self, site: Optional[str] = None, limit: int = 20) -> List[dict]: ...

    def running_job(self, site: str) -> Optional[dict]:
        for j in self.list_jobs(site, limit=5):
            if j["status"] in ("queued", "running"):
                return j
        return None

    @abc.abstractmethod
    def fail_unfinished_jobs(self, reason: str) -> int:
        """Mark queued/running jobs as failed (called at startup: a restart killed them)."""

    # ---- answer cache
    @abc.abstractmethod
    def cache_get(self, key: str) -> Optional[dict]: ...

    @abc.abstractmethod
    def cache_put(self, key: str, site: Optional[str], resp: dict) -> None: ...

    @abc.abstractmethod
    def cache_clear(self, site: Optional[str] = None) -> None: ...

    # ---------------------------------------------------------------- shared rate limits
    shared_rate_limits = False   # True when counters are visible to every server instance

    def rate_hit(self, bucket: str, client: str, window_start: int) -> int:
        """Count one request in (bucket, client, window); return the window's total. Shared stores only."""
        raise NotImplementedError


def normalize_site(cfg: dict) -> dict:
    out = dict(SITE_DEFAULTS)
    out.update({k: v for k, v in cfg.items() if v is not None or k not in SITE_DEFAULTS})
    for k in ("form_domains", "seeds", "allow", "deny"):
        out[k] = list(out.get(k) or [])
    out["thresholds"] = dict(out.get("thresholds") or {})
    out["max_pages"] = int(out.get("max_pages") or 300)
    out["enabled"] = bool(out.get("enabled", True))
    return out
