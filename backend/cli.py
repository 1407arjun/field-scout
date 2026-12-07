"""Command-line entry points.

Uses the same store as the server: Postgres when DATABASE_URL is set, else local files in data/.

  python cli.py sites
  python cli.py refresh <site>            incremental crawl + re-index of changed pages
  python cli.py rebuild <site>            full re-crawl + re-index
  python cli.py check   <site>            report changed/new/removed pages without re-indexing
  python cli.py index   <site>            re-index from a legacy local crawl (data/<site>/pages/*.html)
  python cli.py query   <site> "<label>" [--section ..] [--page-title ..] [--method ..] [--explain]
  python cli.py run-job <id>              run a job queued by the admin page (used by GitHub Actions)
  python cli.py ping-db                   tiny query so a free Supabase project counts as active
  python cli.py init-db                   create tables in DATABASE_URL (safe to re-run)
  python cli.py migrate-to-db [--from data/] [--sites a,b]
                                          copy local sites/chunks/embeddings into DATABASE_URL (no re-crawl)
"""
import argparse
import json
import sys
from pathlib import Path

from app import config, index, refresh, retrieve
from app.explain import explain
from app.store import get_store


def cmd_migrate(src: Path, only):
    from app.store.file_store import FileStore
    from app.store.pg_store import PgStore
    if not config.DATABASE_URL:
        sys.exit("Set DATABASE_URL to the target database first.")
    files = FileStore(src, seed_yaml=config.SITES_FILE)
    pg = get_store()
    if not isinstance(pg, PgStore):
        sys.exit("DATABASE_URL did not select the Postgres store.")
    from app.store import PageUpdate
    for key, cfg in files.list_sites().items():
        if only and key not in only:
            continue
        pg.save_site(key, cfg)
        pages = files.get_pages(key)
        chunks, emb = files.get_index_data(key)
        by_page = {}
        for i, c in enumerate(chunks):
            by_page.setdefault(c.get("page_url") or c["url"], []).append(i)
        updates = []
        for url, page in pages.items():
            idxs = by_page.pop(url, [])
            updates.append(PageUpdate(page, [chunks[i] for i in idxs], emb[idxs] if emb is not None and idxs else None))
        for url, idxs in by_page.items():  # chunks whose page metadata is missing
            updates.append(PageUpdate({"url": url, "status": 200}, [chunks[i] for i in idxs],
                                      emb[idxs] if emb is not None else None))
        pg.apply_refresh(key, updates, [], replace_all=True)
        refreshed = cfg.get("last_refreshed_at") or max(
            (p.get("fetched_at") or 0 for p in pages.values()), default=None) or None
        edited = cfg.get("updated_at")
        pg.mark_site(key, index_version=int(cfg.get("index_version") or 0) + 1, last_refreshed_at=refreshed,
                     updated_at=min(edited, refreshed) if (edited and refreshed) else edited)
        st = pg.stats(key)
        print(f"{key}: {st['pages']} pages, {st['chunks']} chunks migrated")


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("refresh", "rebuild", "check"):
        c = sub.add_parser(name); c.add_argument("site"); c.add_argument("--delay", type=float, default=0.5)
    sub.add_parser("crawl", help="alias for rebuild").add_argument("site")
    i = sub.add_parser("index"); i.add_argument("site"); i.add_argument("--no-embed", action="store_true")
    q = sub.add_parser("query"); q.add_argument("site"); q.add_argument("label")
    for k in ("placeholder", "name", "section", "page-title", "describedby"):
        q.add_argument(f"--{k}", default="")
    q.add_argument("--method", default="hybrid"); q.add_argument("-k", type=int, default=5)
    q.add_argument("--explain", action="store_true")
    sub.add_parser("sites")
    rj = sub.add_parser("run-job"); rj.add_argument("job_id", type=int); rj.add_argument("--delay", type=float, default=0.5)
    sub.add_parser("ping-db")
    sub.add_parser("init-db")
    m = sub.add_parser("migrate-to-db"); m.add_argument("--from", dest="src", default=str(config.DATA_DIR))
    m.add_argument("--sites", default="")
    a = p.parse_args()

    if a.cmd in ("refresh", "rebuild", "check", "crawl"):
        kind = "rebuild" if a.cmd == "crawl" else a.cmd
        job = refresh.start_job(a.site, kind, triggered_by="cli", background=False, delay=getattr(a, "delay", 0.5))
        j = get_store().get_job(job)
        print(j["log"])
        print(f"job #{job}: {j['status']}" + (f" ({j['error']})" if j.get("error") else ""))
    elif a.cmd == "run-job":
        j = refresh.run_queued_job(a.job_id, delay=a.delay)
        print(j["log"])
        print(f"job #{a.job_id}: {j['status']}" + (f" ({j['error']})" if j.get("error") else ""))
        if j["status"] != "succeeded":
            sys.exit(1)
    elif a.cmd == "ping-db":
        print(f"{len(get_store().list_sites())} sites")
    elif a.cmd == "index":
        index.build(a.site, embed=not a.no_embed)
    elif a.cmd == "sites":
        store = get_store()
        for k, v in config.load_sites(fresh=True).items():
            st = store.stats(k)
            f = refresh.freshness(v)
            print(f"{k:10s} {v['name']:10s} {','.join(v['form_domains']):25s} {st['pages']:5d} pages "
                  f"{st['chunks']:6d} chunks  {f['level']}" + ("" if v["enabled"] else "  (disabled)"))
    elif a.cmd == "init-db":
        store = get_store()
        if not hasattr(store, "init_schema"):
            sys.exit("Set DATABASE_URL first (the local file store needs no schema).")
        store.init_schema()
        print("schema ready")
    elif a.cmd == "migrate-to-db":
        cmd_migrate(Path(a.src), set(filter(None, a.sites.split(","))))
    elif a.cmd == "query":
        idx = index.load(a.site)
        field = {"label": a.label, "placeholder": a.placeholder, "name": a.name, "section": a.section,
                 "page_title": a.page_title, "describedby": a.describedby}
        sites = config.load_sites()
        res = retrieve.search(idx, field, method=a.method, k=a.k, thresholds=sites[a.site].get("thresholds"))
        print(f"method={res.method} found={res.found} ({res.reason}) query={res.query.tokens}")
        for r, h in enumerate(res.hits, 1):
            print(f"{r}. [{h.chunk['id']}] score={h.score:.3f} bm25={h.bm25:.1f} cos={h.cosine:.2f} "
                  f"cov={h.label_coverage:.2f}\n   {' > '.join(h.chunk['heading_path'])}\n   {h.chunk['link']}")
        if a.explain:
            print(json.dumps(explain(a.site, sites[a.site]["name"], field, res), indent=2))


if __name__ == "__main__":
    main()
