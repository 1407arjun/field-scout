"""Postgres-backed store (Supabase in production).

DATABASE_URL: use Supabase's connection-pooler URI. Prepared statements are disabled so it also
works through the transaction-mode pooler (port 6543).
"""
import time
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from .base import EDITABLE_SITE_FIELDS, PageUpdate, Store, normalize_site, now

SITE_COLS = ("key", "name", "form_domains", "seeds", "allow", "deny", "max_pages", "thresholds", "enabled",
             "updated_at", "last_refreshed_at", "last_checked_at", "last_check", "index_version")
JOB_COLS = ("id", "site_key", "kind", "status", "triggered_by", "created_at", "started_at", "finished_at",
            "pages_new", "pages_changed", "pages_unchanged", "pages_removed", "chunks_total", "error", "log")
MARKABLE = {"updated_at", "last_refreshed_at", "last_checked_at", "last_check", "index_version"}
JOB_UPDATABLE = set(JOB_COLS) - {"id", "site_key", "kind", "created_at", "log"}


class PgStore(Store):
    def __init__(self, dsn: str, min_size: int = 1, max_size: int = 4):
        from psycopg_pool import ConnectionPool
        self.pool = ConnectionPool(dsn, min_size=min_size, max_size=max_size, open=True,
                                   kwargs={"prepare_threshold": None, "autocommit": False})

    def close(self):
        self.pool.close()

    def init_schema(self):
        sql = (Path(__file__).with_name("schema.sql")).read_text()
        with self.pool.connection() as conn:
            conn.execute(sql)

    # ---------------------------------------------------------------- helpers
    def _rows(self, sql, params=(), cols=None):
        with self.pool.connection() as conn:
            cur = conn.execute(sql, params)
            names = cols or [d.name for d in cur.description]
            return [dict(zip(names, r)) for r in cur.fetchall()]

    def _exec(self, sql, params=()):
        with self.pool.connection() as conn:
            conn.execute(sql, params)

    # ---------------------------------------------------------------- sites
    def list_sites(self) -> Dict[str, dict]:
        rows = self._rows(f"SELECT {', '.join(SITE_COLS)} FROM sites ORDER BY key")
        return {r.pop("key"): normalize_site(r) for r in rows}

    def get_site(self, key: str) -> Optional[dict]:
        rows = self._rows(f"SELECT {', '.join(SITE_COLS)} FROM sites WHERE key = %s", (key,))
        if not rows:
            return None
        rows[0].pop("key")
        return normalize_site(rows[0])

    def save_site(self, key: str, cfg: dict) -> None:
        from psycopg.types.json import Jsonb
        cur = self.get_site(key) or normalize_site({})
        cur.update({k: cfg[k] for k in EDITABLE_SITE_FIELDS if k in cfg})
        cur = normalize_site(cur)
        vals = [cur[k] for k in EDITABLE_SITE_FIELDS]
        vals[EDITABLE_SITE_FIELDS.index("thresholds")] = Jsonb(cur["thresholds"])
        cols = ", ".join(EDITABLE_SITE_FIELDS)
        updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in EDITABLE_SITE_FIELDS)
        self._exec(f"INSERT INTO sites (key, {cols}, updated_at) VALUES (%s, {', '.join(['%s'] * len(vals))}, %s) "
                   f"ON CONFLICT (key) DO UPDATE SET {updates}, updated_at = EXCLUDED.updated_at",
                   [key, *vals, now()])

    def mark_site(self, key: str, **fields) -> None:
        from psycopg.types.json import Jsonb
        fields = {k: v for k, v in fields.items() if k in MARKABLE}
        if not fields:
            return
        sets = ", ".join(f"{k} = %s" for k in fields)
        vals = [Jsonb(v) if k == "last_check" and v is not None else v for k, v in fields.items()]
        self._exec(f"UPDATE sites SET {sets} WHERE key = %s", [*vals, key])

    def delete_site(self, key: str) -> None:
        with self.pool.connection() as conn:
            conn.execute("DELETE FROM help_cache WHERE site_key = %s", (key,))
            conn.execute("DELETE FROM sites WHERE key = %s", (key,))  # cascades to pages/chunks/jobs

    # ---------------------------------------------------------------- pages + chunks
    def get_pages(self, site: str) -> Dict[str, dict]:
        rows = self._rows("SELECT url, title, content_hash, etag, last_modified, status, fetched_at, links "
                          "FROM pages WHERE site_key = %s", (site,))
        return {r["url"]: r for r in rows}

    def get_index_data(self, site: str):
        with self.pool.connection() as conn:
            cur = conn.execute("SELECT data, embedding FROM chunks WHERE site_key = %s ORDER BY page_url, seq", (site,))
            rows = cur.fetchall()
        chunks = [r[0] for r in rows]
        vecs = [r[1] for r in rows]
        emb = None
        if rows and all(v is not None for v in vecs):
            emb = np.asarray(vecs, dtype=np.float32)
        return chunks, emb

    def stats(self, site: str) -> dict:
        r = self._rows("SELECT (SELECT count(*) FROM pages WHERE site_key = %s) AS pages, "
                       "(SELECT count(*) FROM chunks WHERE site_key = %s) AS chunks", (site, site))[0]
        return {"pages": int(r["pages"]), "chunks": int(r["chunks"])}

    def apply_refresh(self, site: str, updates: List[PageUpdate], removed_urls: List[str],
                      replace_all: bool = False) -> None:
        from psycopg.types.json import Jsonb
        with self.pool.connection() as conn:  # one transaction: readers see the old or the new index, never a mix
            if replace_all:
                conn.execute("DELETE FROM chunks WHERE site_key = %s", (site,))
                conn.execute("DELETE FROM pages WHERE site_key = %s", (site,))
            if removed_urls:
                conn.execute("DELETE FROM chunks WHERE site_key = %s AND page_url = ANY(%s)", (site, removed_urls))
                conn.execute("DELETE FROM pages WHERE site_key = %s AND url = ANY(%s)", (site, removed_urls))
            with conn.cursor() as cur:
                for u in updates:
                    p = u.page
                    cur.execute(
                        "INSERT INTO pages (site_key, url, title, content_hash, etag, last_modified, status, fetched_at, links) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (site_key, url) DO UPDATE SET "
                        "title = EXCLUDED.title, content_hash = EXCLUDED.content_hash, etag = EXCLUDED.etag, "
                        "last_modified = EXCLUDED.last_modified, status = EXCLUDED.status, "
                        "fetched_at = EXCLUDED.fetched_at, links = EXCLUDED.links",
                        (site, p["url"], p.get("title"), p.get("content_hash"), p.get("etag"), p.get("last_modified"),
                         p.get("status"), p.get("fetched_at"), p.get("links")))
                    if u.chunks is None:
                        continue
                    cur.execute("DELETE FROM chunks WHERE site_key = %s AND page_url = %s", (site, p["url"]))
                    rows = []
                    for seq, c in enumerate(u.chunks):
                        vec = None
                        if u.vectors is not None and seq < len(u.vectors):
                            vec = [float(x) for x in u.vectors[seq]]
                        rows.append((site, c["id"], p["url"], seq, Jsonb(c), vec))
                    if rows:
                        cur.executemany("INSERT INTO chunks (site_key, id, page_url, seq, data, embedding) "
                                        "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (site_key, id) DO UPDATE SET "
                                        "page_url = EXCLUDED.page_url, seq = EXCLUDED.seq, data = EXCLUDED.data, "
                                        "embedding = EXCLUDED.embedding", rows)

    # ---------------------------------------------------------------- jobs
    def create_job(self, site: str, kind: str, triggered_by: str = "admin") -> int:
        with self.pool.connection() as conn:
            return conn.execute("INSERT INTO refresh_jobs (site_key, kind, status, triggered_by, created_at) "
                                "VALUES (%s, %s, 'queued', %s, %s) RETURNING id",
                                (site, kind, triggered_by, now())).fetchone()[0]

    def update_job(self, job_id: int, **fields) -> None:
        fields = {k: v for k, v in fields.items() if k in JOB_UPDATABLE}
        if fields:
            sets = ", ".join(f"{k} = %s" for k in fields)
            self._exec(f"UPDATE refresh_jobs SET {sets} WHERE id = %s", [*fields.values(), job_id])

    def append_job_log(self, job_id: int, line: str) -> None:
        self._exec("UPDATE refresh_jobs SET log = right(coalesce(log, '') || %s, 20000) WHERE id = %s",
                   (line + "\n", job_id))

    def get_job(self, job_id: int) -> Optional[dict]:
        rows = self._rows(f"SELECT {', '.join(JOB_COLS)} FROM refresh_jobs WHERE id = %s", (job_id,))
        return rows[0] if rows else None

    def list_jobs(self, site: Optional[str] = None, limit: int = 20) -> List[dict]:
        if site is None:
            return self._rows(f"SELECT {', '.join(JOB_COLS)} FROM refresh_jobs ORDER BY id DESC LIMIT %s", (limit,))
        return self._rows(f"SELECT {', '.join(JOB_COLS)} FROM refresh_jobs WHERE site_key = %s "
                          f"ORDER BY id DESC LIMIT %s", (site, limit))

    def fail_unfinished_jobs(self, reason: str) -> int:
        with self.pool.connection() as conn:
            cur = conn.execute("UPDATE refresh_jobs SET status = 'failed', error = %s, finished_at = %s "
                               "WHERE status IN ('queued', 'running')", (reason, now()))
            return cur.rowcount

    # ---------------------------------------------------------------- cache
    def cache_get(self, key: str) -> Optional[dict]:
        rows = self._rows("SELECT resp FROM help_cache WHERE key = %s", (key,))
        return rows[0]["resp"] if rows else None

    def cache_put(self, key: str, site: Optional[str], resp: dict) -> None:
        from psycopg.types.json import Jsonb
        self._exec("INSERT INTO help_cache (key, site_key, resp, created_at) VALUES (%s, %s, %s, %s) "
                   "ON CONFLICT (key) DO UPDATE SET resp = EXCLUDED.resp, created_at = EXCLUDED.created_at",
                   (key, site, Jsonb(resp), now()))

    shared_rate_limits = True

    def rate_hit(self, bucket: str, client: str, window_start: int) -> int:
        with self.pool.connection() as conn:
            n = conn.execute("INSERT INTO rate_limits (bucket, client, window_start, hits) VALUES (%s, %s, %s, 1) "
                             "ON CONFLICT (bucket, client, window_start) DO UPDATE SET hits = rate_limits.hits + 1 "
                             "RETURNING hits", (bucket, client, window_start)).fetchone()[0]
            if n == 1 and hash((client, window_start)) % 50 == 0:   # occasional cleanup of old windows
                conn.execute("DELETE FROM rate_limits WHERE window_start < %s", (window_start - 86400,))
            return n

    def cache_clear(self, site: Optional[str] = None) -> None:
        if site is None:
            self._exec("DELETE FROM help_cache")
        else:
            self._exec("DELETE FROM help_cache WHERE site_key = %s", (site,))
