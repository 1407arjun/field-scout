"""FastAPI service used by the browser extension.

Run:  cd backend && ../.venv/bin/uvicorn app.api:app --port 8000
"""
import hashlib
import json
from collections import OrderedDict
from contextlib import asynccontextmanager
from typing import List, Optional

import secrets

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from pydantic import BaseModel

from . import admin, config, index, ratelimit, retrieve
from .explain import explain, not_found
from .store import get_store

@asynccontextmanager
async def lifespan(_app):
    _startup()
    yield


app = FastAPI(title="FieldScout API", version="0.2", lifespan=lifespan)
# Public endpoints are called from the extension's service worker; no credentials are involved.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["Content-Type"])
# Admin sessions: signed cookie. Without SESSION_SECRET a random per-process key is used (logins reset on restart).
app.add_middleware(SessionMiddleware, secret_key=config.SESSION_SECRET or secrets.token_urlsafe(32),
                   session_cookie="fieldscout_admin", max_age=12 * 3600, same_site="strict",
                   https_only=config.SECURE_COOKIES)
app.include_router(admin.router)
app.mount("/admin/static", StaticFiles(directory=str(config.ROOT / "backend" / "app" / "static")), name="admin-static")


@app.exception_handler(admin.NotLoggedIn)
def _not_logged_in(request: Request, exc: admin.NotLoggedIn):
    if request.url.path.startswith("/admin/api/"):
        return JSONResponse({"error": "Not signed in"}, status_code=401)
    return RedirectResponse("/admin/login", status_code=303)


class FieldContext(BaseModel):
    label: str = ""
    placeholder: str = ""
    name: str = ""
    id: str = ""
    type: str = ""
    describedby: str = ""
    section: str = ""
    page_title: str = ""


class HelpRequest(BaseModel):
    page_url: str = ""
    hostname: str
    field: FieldContext
    method: str = "hybrid"
    use_llm: bool = True   # False = fast extractive answer (popup can show it while the LLM runs)
    debug: bool = False


class Source(BaseModel):
    title: str
    heading: str
    url: str


class HelpResponse(BaseModel):
    found: bool
    mode: str
    site: Optional[str]
    summary: str
    format_hint: str
    example: str
    sources: List[Source]
    debug: Optional[dict] = None


_CACHE: "OrderedDict[str, dict]" = OrderedDict()   # in-process LRU in front of the store's cache
_CACHE_MAX = 512


def _startup():
    if config.ON_VERCEL and not config.DATABASE_URL:
        raise RuntimeError("DATABASE_URL must be set on Vercel (the file store needs a writable disk)")
    store = get_store()
    if config.JOB_RUNNER == "thread":  # jobs run inside this process, so any left unfinished died with it
        n = store.fail_unfinished_jobs("server restarted while the job was running")
        if n:
            print(f"marked {n} interrupted refresh job(s) as failed")
    if config.ON_VERCEL:  # serverless: load indexes and the model lazily, on the first request that needs them
        return
    # Load indexes and the embedding model up front so the first request is fast.
    for key, cfg in config.load_sites(fresh=True).items():
        if cfg.get("enabled", True):
            index.load(key)
    if index.dense_available():
        index.embed_texts(["warm up"])


@app.get("/health")
def health():
    return {"status": "ok"}


PRIVACY_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>FieldScout privacy policy</title>
<link rel="icon" href="/admin/static/favicon.png">
<style>body{font:16px/1.55 system-ui,-apple-system,sans-serif;max-width:44rem;margin:2rem auto;padding:0 1rem;color:#1b1b1b}
h1{font-size:1.6rem}h2{font-size:1.15rem;margin-top:1.8rem}code{background:#f2f2f2;padding:0 .25rem;border-radius:3px}</style>
</head><body>
<h1>FieldScout privacy policy</h1>
<p><em>Last updated: December 2026</em></p>
<p>FieldScout is a browser extension that explains web form fields using the website's official documentation.
This page describes what the extension and its server (<code>field-scout-api.vercel.app</code>) handle.</p>

<h2>What is sent, and when</h2>
<p>Nothing is sent while you browse. Only when you open FieldScout's help for a form field (by clicking the
<strong>?</strong> badge or pressing Alt+/) does the extension send the server:</p>
<ul>
<li>the page's address <strong>without</strong> its query string or fragment (for example <code>https://github.com/settings/tokens/new</code>) and its hostname;</li>
<li>a description of that one field: its visible label, placeholder, <code>name</code> and <code>id</code> attributes, input type,
helper text, the nearest section heading, and the page title.</li>
</ul>
<p>FieldScout <strong>never reads or sends what you type into a field</strong>, and it does not read cookies, passwords,
browsing history, or other pages.</p>

<h2>How it is used</h2>
<ul>
<li>The server searches the documentation it has indexed for that website and returns an explanation with links to the sources.</li>
<li>For supported websites, the field description and the matching documentation passages are sent to the
University of Illinois <a href="https://chat.illinois.edu">Illinois Chat</a> API to write a short summary.</li>
<li>Generated explanations are cached so the next person asking about the same field gets an instant answer. The cache stores the
explanation keyed by a hash of the website and field description; it does not store the page address or anything identifying you.</li>
<li>To prevent abuse, the server counts requests per network address for a few minutes. It stores only a salted one-way
hash of the address, never the address itself, and old counters are deleted within a day.</li>
<li>The hosting provider (Vercel) keeps standard short-lived request logs (time, path, status, IP address) for operating the service.</li>
</ul>

<h2>What is stored in your browser</h2>
<p>Your FieldScout settings (on/off, the backend URL, and websites where you turned it off) are saved with Chrome's
<code>storage.sync</code>, which Chrome may sync across your signed-in browsers. Answers are kept in memory on the open page only.</p>

<h2>What FieldScout does not do</h2>
<ul>
<li>It does not sell or share data with anyone other than the services named above, and does not use it for advertising or profiling.</li>
<li>It does not collect personally identifiable information, health, financial, authentication, or location data, or your keystrokes.</li>
<li>It does not use or transfer data for creditworthiness or lending purposes.</li>
</ul>

<h2>Choices</h2>
<p>You can turn FieldScout off entirely or for specific websites on its options page, or remove the extension at any time.</p>

<h2>Contact</h2>
<p>FieldScout was built as a course project for CS 410 (Text Information Systems) at the University of Illinois Urbana-Champaign.
Questions and issues can be raised on the project's
<a href="https://github.com/1407arjun/field-scout/issues">GitHub repository</a>.</p>
</body></html>"""


@app.get("/privacy", response_class=HTMLResponse)
def privacy():
    return PRIVACY_HTML


@app.get("/sites")
def sites():
    store = get_store()
    out = {}
    for key, cfg in config.load_sites().items():
        if not cfg.get("enabled", True):
            continue
        out[key] = {"name": cfg["name"], "form_domains": cfg["form_domains"],
                    "indexed": store.stats(key)["chunks"] > 0, "last_refreshed_at": cfg.get("last_refreshed_at")}
    return out


def cache_key(req: HelpRequest, site: Optional[str], version: int) -> str:
    # The site's index_version is part of the key, so a refresh automatically bypasses old answers.
    raw = json.dumps([req.hostname.lower(), req.field.model_dump(), req.method, req.use_llm, site, version],
                     sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()


@app.post("/help", response_model=HelpResponse)
def help_for_field(req: HelpRequest, request: Request):
    sites_cfg = config.load_sites()
    site = config.site_for_hostname(req.hostname, sites_cfg)
    version = int((sites_cfg.get(site) or {}).get("index_version") or 0) if site else 0
    key = cache_key(req, site, version)
    store = get_store()
    resp = None
    if key in _CACHE:
        _CACHE.move_to_end(key)
        resp = dict(_CACHE[key])
    elif req.use_llm:
        stored = store.cache_get(key)
        if stored is not None:
            resp = dict(stored)
            _remember(key, resp)
    if resp is None:
        ratelimit.check(request, llm=req.use_llm and site is not None)
        resp = _compute(req, site, sites_cfg)
        transient = "llm error" in resp.get("debug", {}).get("reason", "")
        if not transient:  # don't cache answers degraded by a temporary LLM failure
            _remember(key, resp)
            if resp["mode"] == "llm":
                store.cache_put(key, site, resp)
    resp["debug"] = resp.get("debug") if req.debug else None
    return resp


def _remember(key: str, resp: dict) -> None:
    _CACHE[key] = resp
    if len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)


def _compute(req: HelpRequest, site: Optional[str], sites_cfg: dict) -> dict:
    if site is None:
        return not_found(None, f"no documentation configured for {req.hostname}")
    idx = index.load(site)
    if not idx.chunks:
        return not_found(site, "site has not been indexed yet")
    field = req.field.model_dump()
    res = retrieve.search(idx, field, method=req.method, thresholds=sites_cfg[site].get("thresholds"))
    out = explain(site, sites_cfg[site]["name"], field, res, use_llm=req.use_llm)
    out.setdefault("debug", {}).update({"method": res.method, **res.debug,
                                        "hits": [h.chunk["id"] for h in res.hits]})
    return out


# ---------------------------------------------------------------- demo pages (local development only)
# /demo/                -> list of saved form fixtures
# /demo/{site}/{page}   -> fixture HTML with the extension's content script injected via a chrome.* shim,
#                          so the popup can be tried without logging in to the real site or installing the extension.
_EXT_DIR = config.ROOT / "extension"
_FIXTURES = config.ROOT / "eval" / "fixtures"


@app.get("/demo/", response_class=HTMLResponse)
def demo_index():
    sites_cfg = config.load_sites()
    items = []
    for site_dir in sorted(p for p in _FIXTURES.iterdir() if p.is_dir()):
        for page in sorted(site_dir.glob("*.html")):
            items.append(f'<li><a href="/demo/{site_dir.name}/{page.stem}">{site_dir.name} / {page.stem}</a></li>')
    names = ", ".join(v["name"] for v in sites_cfg.values())
    return f"<!doctype html><title>FieldScout demo</title><h1>FieldScout demo forms</h1><p>Sites: {names}</p><ul>{''.join(items)}</ul>"


@app.get("/demo/{site}/{page}", response_class=HTMLResponse)
def demo_page(site: str, page: str):
    sites_cfg = config.load_sites()
    path = (_FIXTURES / site / f"{page}.html").resolve()
    if site not in sites_cfg or _FIXTURES.resolve() not in path.parents or not path.exists():
        raise HTTPException(404)
    html = path.read_text(encoding="utf-8")
    host = sites_cfg[site]["form_domains"][0]
    inject = (f'<script>window.__FIELDSCOUT_DEMO_HOST={json.dumps(host)};</script>'
              '<script src="/demo-assets/chrome_shim.js"></script><script src="/demo-assets/content.js"></script>')
    return html.replace("</body>", inject + "</body>") if "</body>" in html else html + inject


@app.get("/demo-assets/{name}")
def demo_asset(name: str):
    files = {"chrome_shim.js": _EXT_DIR / "test" / "chrome_shim.js", "content.js": _EXT_DIR / "content.js"}
    if name not in files:
        raise HTTPException(404)
    return FileResponse(files[name], media_type="application/javascript")
