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
from fastapi.exception_handlers import http_exception_handler
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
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


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, exc: StarletteHTTPException):
    """Admin pages get a styled error page; the API and admin JSON endpoints keep FastAPI's JSON errors."""
    path = request.url.path
    if path.startswith("/admin") and not path.startswith(("/admin/api/", "/admin/static/")):
        titles = {400: "Request not completed", 403: "Not allowed", 404: "Not found", 409: "Can't do that right now"}
        detail = exc.detail if isinstance(exc.detail, str) and exc.detail not in ("Not Found",) else "That page doesn't exist."
        return admin.render(request, "admin/message.html", status_code=exc.status_code,
                            title=titles.get(exc.status_code, "Something went wrong"), message=detail, level="error")
    return await http_exception_handler(request, exc)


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


def _page(request: Request, name: str, **ctx):
    return admin.templates.TemplateResponse(request, f"public/{name}.html", ctx)


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    sites = [v for v in config.load_sites().values() if v.get("enabled", True)]
    return _page(request, "home", sites=sites)


@app.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request):
    return _page(request, "privacy")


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
def demo_index(request: Request):
    sites_cfg = config.load_sites()
    groups = []
    for site_dir in sorted(p for p in _FIXTURES.iterdir() if p.is_dir()):
        pages = [{"url": f"/demo/{site_dir.name}/{page.stem}", "title": page.stem.replace("_", " ").capitalize()}
                 for page in sorted(site_dir.glob("*.html"))]
        if pages and site_dir.name in sites_cfg:
            groups.append((sites_cfg[site_dir.name]["name"], pages))
    return _page(request, "demo", groups=groups)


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
