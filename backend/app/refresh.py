"""Admin-triggered documentation maintenance: change checks, incremental refresh, full rebuild,
and crawl-scope preview. Nothing here runs on a schedule; jobs start from the admin UI or CLI.

Job kinds:
  check    read-only: conditional GET of every stored page (+ seed pages for new links); reports
           changed / new / removed pages and records the result on the site (staleness signal).
  refresh  incremental: re-crawl with conditional requests; unchanged pages keep their chunks,
           changed/new pages are re-chunked and re-embedded, vanished pages are dropped.
  rebuild  full: re-download and re-index everything (after extraction or big config changes).
"""
import threading
import time
import traceback
from typing import Dict, List, Optional

from . import config, index
from .crawl import CrawlRun, extract_links, fetch, in_scope, make_client, normalize
from .extract import content_hash
from .store import PageUpdate, get_store

KINDS = ("check", "refresh", "rebuild")
_threads: Dict[int, threading.Thread] = {}


class JobLogger:
    def __init__(self, store, job_id: int):
        self.store, self.job_id = store, job_id

    def __call__(self, msg: str):
        self.store.append_job_log(self.job_id, time.strftime("%H:%M:%S ") + msg)


def start_job(site: str, kind: str, triggered_by: str = "admin", background: bool = True,
              client=None, delay: float = 0.5) -> int:
    """Create a job and run it (in a thread by default). Raises ValueError if the site is busy."""
    if kind not in KINDS:
        raise ValueError(f"unknown job kind {kind!r}")
    store = get_store()
    if store.get_site(site) is None:
        raise ValueError(f"unknown site {site!r}")
    busy = store.running_job(site)
    if busy and time.time() - float(busy.get("created_at") or 0) > config.JOB_STALE_MINUTES * 60:
        # A runner that died (server restart, cancelled workflow) never finishes its job; don't block forever.
        store.update_job(busy["id"], status="failed", finished_at=time.time(),
                         error=f"no result after {config.JOB_STALE_MINUTES:g} minutes; marked as failed")
        busy = None
    if busy:
        raise ValueError(f"site {site!r} already has a {busy['kind']} job running (#{busy['id']})")
    job_id = store.create_job(site, kind, triggered_by)
    args = (site, kind, job_id, client, delay)
    if background and config.JOB_RUNNER == "github":
        _dispatch_github(store, job_id, client)
    elif background:
        t = threading.Thread(target=_run_job, args=args, daemon=True, name=f"job-{job_id}")
        _threads[job_id] = t
        t.start()
    else:
        _run_job(*args)
    return job_id


def _dispatch_github(store, job_id: int, client=None) -> None:
    """Start .github/workflows/refresh.yml for this job. The workflow runs `cli.py run-job <id>`."""
    import httpx
    log = JobLogger(store, job_id)
    if not (config.GITHUB_REPO and config.GH_DISPATCH_TOKEN):
        store.update_job(job_id, status="failed", finished_at=time.time(),
                         error="JOB_RUNNER=github needs GITHUB_REPO and GH_DISPATCH_TOKEN")
        return
    url = (f"https://api.github.com/repos/{config.GITHUB_REPO}/actions/workflows/"
           f"{config.GITHUB_WORKFLOW}/dispatches")
    try:
        r = (client or httpx).post(url, json={"ref": config.GITHUB_REF, "inputs": {"job_id": str(job_id)}},
                                   headers={"Authorization": f"Bearer {config.GH_DISPATCH_TOKEN}",
                                            "Accept": "application/vnd.github+json",
                                            "X-GitHub-Api-Version": "2022-11-28"}, timeout=20)
        if r.status_code != 204:
            raise RuntimeError(f"GitHub returned {r.status_code}: {r.text[:200]}")
    except Exception as e:  # noqa: BLE001 - shown on the admin page
        store.update_job(job_id, status="failed", finished_at=time.time(),
                         error=f"could not start the GitHub Actions workflow: {e}")
        return
    log(f"queued on GitHub Actions ({config.GITHUB_REPO}, workflow {config.GITHUB_WORKFLOW}); "
        "it usually starts within a minute")


def run_queued_job(job_id: int, client=None, delay: float = 0.5) -> dict:
    """Run a job created elsewhere (by the Vercel admin page). Used by `cli.py run-job`."""
    store = get_store()
    job = store.get_job(job_id)
    if job is None:
        raise ValueError(f"no job #{job_id}")
    if job["status"] != "queued":
        raise ValueError(f"job #{job_id} is {job['status']}, not queued")
    _run_job(job["site_key"], job["kind"], job_id, client=client, delay=delay)
    return store.get_job(job_id)


def _run_job(site: str, kind: str, job_id: int, client=None, delay: float = 0.5):
    import os
    store = get_store()
    log = JobLogger(store, job_id)
    store.update_job(job_id, status="running", started_at=time.time())
    if os.getenv("GITHUB_RUN_ID"):
        log(f"running on GitHub Actions: {os.getenv('GITHUB_SERVER_URL', 'https://github.com')}/"
            f"{os.getenv('GITHUB_REPOSITORY', '')}/actions/runs/{os.environ['GITHUB_RUN_ID']}")
    try:
        if kind == "check":
            counts = check_for_changes(site, log, client=client)
        else:
            counts = refresh_site(site, log, full=(kind == "rebuild"), client=client, delay=delay)
        store.update_job(job_id, status="succeeded", finished_at=time.time(), **counts)
        log("done")
    except Exception as e:  # noqa: BLE001 - surface every failure in the admin UI
        store.update_job(job_id, status="failed", finished_at=time.time(), error=f"{e.__class__.__name__}: {e}")
        log(traceback.format_exc(limit=5))
    finally:
        _threads.pop(job_id, None)


# ---------------------------------------------------------------- check (read-only)
def check_for_changes(site: str, log=print, client=None) -> dict:
    store = get_store()
    cfg = store.get_site(site)
    known = store.get_pages(site)
    allow, deny = cfg["allow"], cfg["deny"]
    changed, removed, errors, new = [], [], [], set()
    unchanged = 0
    own = client is None
    client = client or make_client()
    try:
        targets = list(known) + [normalize(s) for s in cfg["seeds"] if normalize(s) not in known]
        log(f"checking {len(targets)} pages")
        for i, url in enumerate(targets, 1):
            if url in known and not in_scope(url, allow, deny) and url not in map(normalize, cfg["seeds"]):
                removed.append(url)  # scope changed: page will be dropped on the next refresh
                continue
            f = fetch(client, url, known.get(url))
            if f.kind == "not_modified":
                unchanged += 1
                links = known[url].get("links") or []
            elif f.kind == "ok":
                links = extract_links(f.html, f.url, allow, deny)
                if url not in known:
                    new.add(url)
                elif content_hash(f.html, f.url) != known[url].get("content_hash"):
                    changed.append(url)
                else:
                    unchanged += 1
            elif f.kind == "gone" and url in known:
                removed.append(url)
                links = []
            else:
                errors.append(url)
                links = []
            new.update(l for l in links if l not in known)
            if i % 25 == 0:
                log(f"  {i}/{len(targets)} checked")
    finally:
        if own:
            client.close()
    result = {"checked_at": time.time(), "changed": len(changed), "new": len(new), "removed": len(removed),
              "unchanged": unchanged, "errors": len(errors),
              "changed_urls": changed[:50], "new_urls": sorted(new)[:50], "removed_urls": removed[:50]}
    store.mark_site(site, last_checked_at=result["checked_at"], last_check=result)
    config.invalidate_sites()
    log(f"{len(changed)} changed, {len(new)} new, {len(removed)} removed, {unchanged} unchanged, {len(errors)} errors")
    return {"pages_changed": len(changed), "pages_new": len(new), "pages_removed": len(removed),
            "pages_unchanged": unchanged}


# ---------------------------------------------------------------- refresh / rebuild
def refresh_site(site: str, log=print, full: bool = False, client=None, delay: float = 0.5) -> dict:
    store = get_store()
    cfg = store.get_site(site)
    known = {} if full else store.get_pages(site)
    old_pages = store.get_pages(site)
    run = CrawlRun(cfg, known=known, delay=delay, client=client)
    updates: List[PageUpdate] = []
    removed: List[str] = []
    counts = {"pages_new": 0, "pages_changed": 0, "pages_unchanged": 0, "pages_removed": 0}
    ok_or_unchanged, errors, n = 0, 0, 0
    embed = index.dense_available()
    log(f"{'full rebuild' if full else 'incremental refresh'}: {len(old_pages)} pages stored, "
        f"max {cfg['max_pages']} pages")
    for f in run:
        n += 1
        now = time.time()
        prev = old_pages.get(f.url)
        if f.kind == "not_modified":
            updates.append(PageUpdate({**prev, "fetched_at": now, "status": 304}))
            counts["pages_unchanged"] += 1
            ok_or_unchanged += 1
        elif f.kind == "ok":
            ok_or_unchanged += 1
            h = content_hash(f.html, f.url)
            page = {"url": f.url, "content_hash": h, "etag": f.etag, "last_modified": f.last_modified,
                    "status": 200, "fetched_at": now, "links": f.links, "title": (prev or {}).get("title")}
            if not full and prev and prev.get("content_hash") == h:
                updates.append(PageUpdate(page))  # same docs text: keep chunks + embeddings
                counts["pages_unchanged"] += 1
            else:
                title, chunks = index.chunks_for_page(f.html, f.url, site)
                page["title"] = title
                vecs = index.embed_texts([index.doc_text_for_index(c) for c in chunks]) if (embed and chunks) else None
                updates.append(PageUpdate(page, chunks, vecs))
                counts["pages_changed" if prev else "pages_new"] += 1
        elif f.kind == "gone":
            if f.url in old_pages:
                removed.append(f.url)
        elif f.kind == "error":
            errors += 1
        if n % 25 == 0:
            log(f"  {n} pages crawled ({counts['pages_new']} new, {counts['pages_changed']} changed, "
                f"{counts['pages_unchanged']} unchanged)")

    if ok_or_unchanged == 0:
        raise RuntimeError(f"no pages could be fetched ({errors} errors) - check the seed URLs and allow prefixes"
                           + ("; keeping the existing index" if old_pages else ""))

    visited = {u.page["url"] for u in updates}
    if not full:
        for url in old_pages:
            if url in visited or url in removed:
                continue
            if not in_scope(url, cfg["allow"], cfg["deny"]) and url not in map(normalize, cfg["seeds"]):
                removed.append(url)        # admin narrowed the scope
            elif run.complete:
                removed.append(url)        # no longer linked from anywhere in scope
    counts["pages_removed"] = len(removed) if not full else max(len(set(old_pages) - visited), 0)

    store.apply_refresh(site, updates, removed, replace_all=full)
    changed_index = full or counts["pages_new"] or counts["pages_changed"] or counts["pages_removed"]
    if changed_index:
        index.bump_version(site)
        store.cache_clear(site)
    else:
        store.mark_site(site, last_refreshed_at=time.time())
        config.invalidate_sites()
    store.mark_site(site, last_check=None)
    st = store.stats(site)
    counts["chunks_total"] = st["chunks"]
    log(f"crawl {'complete' if run.complete else 'stopped at max_pages'}; {errors} fetch errors; "
        f"index now {st['pages']} pages / {st['chunks']} chunks")
    return counts


# ---------------------------------------------------------------- preview
def preview_scope(cfg: dict, client=None, limit: int = 60) -> List[dict]:
    """Fetch only the seed pages and show which of their links would be followed or skipped."""
    from bs4 import BeautifulSoup
    from urllib.parse import urljoin
    allow, deny = cfg.get("allow", []), cfg.get("deny", [])
    own = client is None
    client = client or make_client()
    out = []
    try:
        for seed in cfg.get("seeds", [])[:10]:
            f = fetch(client, normalize(seed))
            entry = {"seed": seed, "status": f.http_status, "error": f.error, "followed": [], "skipped": [],
                     "seed_in_scope": in_scope(normalize(seed), allow, deny)}
            if f.kind == "ok":
                links = []
                for a in BeautifulSoup(f.html, "lxml").find_all("a", href=True):
                    u = normalize(urljoin(f.url, a["href"]))
                    if u.startswith("http"):
                        links.append(u)
                for u in dict.fromkeys(links):
                    (entry["followed"] if in_scope(u, allow, deny) else entry["skipped"]).append(u)
                entry["followed_total"], entry["skipped_total"] = len(entry["followed"]), len(entry["skipped"])
                entry["followed"], entry["skipped"] = entry["followed"][:limit], entry["skipped"][:limit]
            out.append(entry)
    finally:
        if own:
            client.close()
    return out


def freshness(cfg: dict, now: Optional[float] = None) -> dict:
    """Staleness signals for the admin UI."""
    now = now or time.time()
    last = cfg.get("last_refreshed_at")
    age_days = (now - last) / 86400 if last else None
    level = "never" if last is None else "fresh" if age_days < 14 else "aging" if age_days < 45 else "stale"
    config_changed = bool(last and cfg.get("updated_at") and cfg["updated_at"] > last + 1)
    chk = cfg.get("last_check") or {}
    pending = (chk.get("changed", 0) + chk.get("new", 0) + chk.get("removed", 0)) if chk else None
    return {"level": level, "age_days": age_days, "config_changed": config_changed,
            "pending_changes": pending, "last_check": chk or None}
