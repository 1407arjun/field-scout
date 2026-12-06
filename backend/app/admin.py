"""Admin interface: manage documentation sites, preview crawl scope, run checks/refreshes, test queries.

Mounted at /admin by app/api.py. Auth is a single shared password (ADMIN_PASSWORD) exchanged for a
signed session cookie. State-changing requests must come from the admin pages themselves
(Origin/Referer host check) to block cross-site request forgery.
"""
import hmac
import re
import time
from typing import Dict, List, Tuple
from urllib.parse import urlparse

import yaml
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import config, index, ratelimit, refresh, retrieve
from .crawl import in_scope, normalize
from .explain import explain
from .store import get_store
from .store.base import normalize_site

router = APIRouter(prefix="/admin")
templates = Jinja2Templates(directory=str(config.ROOT / "backend" / "app" / "templates"))

KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
HOST_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
THRESHOLD_KEYS = ("min_bm25", "min_label_coverage", "min_cosine")


# ---------------------------------------------------------------- template helpers
def _ago(ts):
    if not ts:
        return "never"
    s = time.time() - float(ts)
    for unit, n in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if s >= n:
            v = int(s // n)
            return f"{v} {unit}{'s' if v != 1 else ''} ago"
    return "just now"


def _dt(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts))) if ts else "–"


templates.env.filters["ago"] = _ago
templates.env.filters["dt"] = _dt


# ---------------------------------------------------------------- auth
class NotLoggedIn(Exception):
    pass


def is_admin(request: Request) -> bool:
    return bool(config.ADMIN_PASSWORD) and request.session.get("admin") is True


def require_admin(request: Request):
    if not is_admin(request):
        raise NotLoggedIn()


def same_origin(request: Request) -> bool:
    """CSRF guard: the Origin (or Referer) host must be this server's host."""
    src = request.headers.get("origin") or request.headers.get("referer")
    if not src:
        return False
    hosts = {request.headers.get("host"), request.headers.get("x-forwarded-host")} - {None}
    return urlparse(src).netloc in hosts


def require_write(request: Request):
    require_admin(request)
    if not same_origin(request):
        raise HTTPException(403, "Cross-origin request rejected")


def render(request: Request, name: str, status_code: int = 200, **ctx):
    return templates.TemplateResponse(request, name, {"is_admin": is_admin(request), **ctx}, status_code=status_code)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return render(request, "admin/login.html", configured=bool(config.ADMIN_PASSWORD), error=None)


@router.post("/login")
def login(request: Request, password: str = Form("")):
    if not config.ADMIN_PASSWORD:
        return render(request, "admin/login.html", configured=False, error=None)
    if not same_origin(request):
        raise HTTPException(403, "Cross-origin request rejected")
    if not ratelimit.allow("login", ratelimit.client_id(request), 5, 300):
        return render(request, "admin/login.html", configured=True,
                      error="Too many attempts. Wait a few minutes and try again.")
    if not hmac.compare_digest(password.encode(), config.ADMIN_PASSWORD.encode()):
        return render(request, "admin/login.html", configured=True, error="Wrong password.")
    request.session.clear()
    request.session["admin"] = True
    request.session["at"] = time.time()
    return RedirectResponse("/admin/", status_code=303)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/admin/login", status_code=303)


# ---------------------------------------------------------------- validation
def _lines(text: str) -> List[str]:
    return [l.strip() for l in (text or "").replace(",", "\n").splitlines() if l.strip()]


def _is_http_url(u: str) -> bool:
    p = urlparse(u)
    return p.scheme in ("http", "https") and bool(p.netloc)


def validate_site(form: Dict[str, str], creating: bool) -> Tuple[str, dict, List[str]]:
    errors = []
    key = (form.get("key") or "").strip().lower()
    if creating:
        if not KEY_RE.match(key):
            errors.append("Key: 2–32 characters, lowercase letters, digits, - or _.")
        elif get_store().get_site(key):
            errors.append(f"A site with key '{key}' already exists.")
    cfg = {
        "name": (form.get("name") or "").strip(),
        "form_domains": [d.lower() for d in _lines(form.get("form_domains"))],
        "seeds": _lines(form.get("seeds")),
        "allow": _lines(form.get("allow")),
        "deny": [l.strip() for l in (form.get("deny") or "").splitlines() if l.strip()],
        "enabled": form.get("enabled") in ("on", "true", "1", True),
    }
    if not cfg["name"]:
        errors.append("Name is required.")
    if not cfg["form_domains"]:
        errors.append("Add at least one form domain (the website whose forms these docs explain).")
    for d in cfg["form_domains"]:
        if not HOST_RE.match(d):
            errors.append(f"Form domain '{d}' is not a hostname (e.g. github.com, no https://).")
    if not cfg["allow"]:
        errors.append("Add at least one allowed URL prefix.")
    for a in cfg["allow"]:
        if not _is_http_url(a):
            errors.append(f"Allowed prefix '{a}' must start with http:// or https://.")
    if not cfg["seeds"]:
        errors.append("Add at least one seed URL.")
    for s in cfg["seeds"]:
        if not _is_http_url(s):
            errors.append(f"Seed '{s}' must be a full http(s) URL.")
        elif cfg["allow"] and not in_scope(normalize(s), cfg["allow"], cfg["deny"]):
            errors.append(f"Seed '{s}' is outside the allowed prefixes (or matches a deny pattern).")
    try:
        cfg["max_pages"] = int(form.get("max_pages") or 300)
        if not 1 <= cfg["max_pages"] <= 5000:
            raise ValueError
    except ValueError:
        errors.append("Max pages must be a whole number between 1 and 5000.")
        cfg["max_pages"] = 300
    th = {}
    for k in THRESHOLD_KEYS:
        v = (form.get(k) or "").strip()
        if v:
            try:
                th[k] = float(v)
            except ValueError:
                errors.append(f"Threshold {k} must be a number.")
    cfg["thresholds"] = th
    return key, cfg, errors


def _form_from_cfg(key: str, cfg: dict) -> dict:
    th = cfg.get("thresholds") or {}
    return {"key": key, "name": cfg.get("name", ""), "form_domains": "\n".join(cfg.get("form_domains", [])),
            "seeds": "\n".join(cfg.get("seeds", [])), "allow": "\n".join(cfg.get("allow", [])),
            "deny": "\n".join(cfg.get("deny", [])), "max_pages": cfg.get("max_pages", 300),
            "enabled": cfg.get("enabled", True), **{k: th.get(k, "") for k in THRESHOLD_KEYS}}


# ---------------------------------------------------------------- pages
@router.get("", include_in_schema=False)
def admin_root():
    return RedirectResponse("/admin/", status_code=307)


@router.get("/", response_class=HTMLResponse)
def sites_page(request: Request):
    require_admin(request)
    store = get_store()
    rows = []
    for key, cfg in store.list_sites().items():
        jobs = store.list_jobs(key, limit=1)
        rows.append({"key": key, "cfg": cfg, "stats": store.stats(key), "fresh": refresh.freshness(cfg),
                     "job": jobs[0] if jobs else None})
    return render(request, "admin/sites.html", rows=rows, defaults={
        "min_bm25": config.DEFAULT_MIN_BM25, "min_label_coverage": config.DEFAULT_MIN_LABEL_COVERAGE,
        "min_cosine": config.DEFAULT_MIN_COSINE})


@router.get("/sites/new", response_class=HTMLResponse)
def new_site_page(request: Request):
    require_admin(request)
    return render(request, "admin/site_form.html", creating=True, form=_form_from_cfg("", normalize_site({})),
                  errors=[], defaults=_threshold_defaults())


def _threshold_defaults():
    return {"min_bm25": config.DEFAULT_MIN_BM25, "min_label_coverage": config.DEFAULT_MIN_LABEL_COVERAGE,
            "min_cosine": config.DEFAULT_MIN_COSINE}


@router.post("/sites", response_class=HTMLResponse)
async def create_site(request: Request):
    require_write(request)
    form = dict(await request.form())
    key, cfg, errors = validate_site(form, creating=True)
    if errors:
        return render(request, "admin/site_form.html", creating=True, form=form, errors=errors,
                      defaults=_threshold_defaults(), status_code=400)
    get_store().save_site(key, cfg)
    config.invalidate_sites()
    return RedirectResponse(f"/admin/sites/{key}?saved=1", status_code=303)


@router.get("/sites/{key}", response_class=HTMLResponse)
def site_page(request: Request, key: str):
    require_admin(request)
    store = get_store()
    cfg = store.get_site(key)
    if cfg is None:
        raise HTTPException(404, "No such site")
    return render(request, "admin/site.html", key=key, cfg=cfg, stats=store.stats(key),
                  fresh=refresh.freshness(cfg), jobs=store.list_jobs(key, limit=15),
                  form=_form_from_cfg(key, cfg), errors=[], defaults=_threshold_defaults(),
                  saved=request.query_params.get("saved"), busy=store.running_job(key))


@router.post("/sites/{key}", response_class=HTMLResponse)
async def update_site(request: Request, key: str):
    require_write(request)
    store = get_store()
    cfg_old = store.get_site(key)
    if cfg_old is None:
        raise HTTPException(404, "No such site")
    form = dict(await request.form())
    form["key"] = key
    _, cfg, errors = validate_site(form, creating=False)
    if errors:
        return render(request, "admin/site.html", key=key, cfg=cfg_old, stats=store.stats(key),
                      fresh=refresh.freshness(cfg_old), jobs=store.list_jobs(key, limit=15), form=form,
                      errors=errors, defaults=_threshold_defaults(), saved=None, busy=store.running_job(key),
                      status_code=400)
    store.save_site(key, cfg)
    config.invalidate_sites()
    return RedirectResponse(f"/admin/sites/{key}?saved=1", status_code=303)


@router.post("/sites/{key}/delete")
def delete_site(request: Request, key: str, confirm: str = Form("")):
    require_write(request)
    if confirm != key:
        raise HTTPException(400, "Type the site key to confirm deletion.")
    store = get_store()
    if store.running_job(key):
        raise HTTPException(409, "Wait for the running job to finish before deleting this site.")
    store.delete_site(key)
    config.invalidate_sites()
    index.invalidate(key)
    return RedirectResponse("/admin/", status_code=303)


@router.post("/sites/{key}/jobs")
def start_job(request: Request, key: str, kind: str = Form(...)):
    require_write(request)
    try:
        refresh.start_job(key, kind, triggered_by="admin")
    except ValueError as e:
        raise HTTPException(409, str(e))
    return RedirectResponse(f"/admin/sites/{key}", status_code=303)


# ---------------------------------------------------------------- JSON endpoints used by admin.js
@router.get("/api/jobs/{job_id}")
def job_status(request: Request, job_id: int):
    require_admin(request)
    j = get_store().get_job(job_id)
    if j is None:
        raise HTTPException(404)
    return j


@router.post("/api/preview")
async def preview(request: Request):
    require_write(request)
    form = dict(await request.form())
    cfg = {"seeds": _lines(form.get("seeds")), "allow": _lines(form.get("allow")),
           "deny": [l.strip() for l in (form.get("deny") or "").splitlines() if l.strip()]}
    if not cfg["seeds"]:
        return JSONResponse({"error": "Add at least one seed URL."}, status_code=400)
    if any(not _is_http_url(s) for s in cfg["seeds"]):
        return JSONResponse({"error": "Seeds must be full http(s) URLs."}, status_code=400)
    return {"results": refresh.preview_scope(cfg)}


@router.post("/api/sites/{key}/test")
async def test_query(request: Request, key: str):
    require_write(request)
    form = dict(await request.form())
    cfg = config.load_sites(fresh=True).get(key)
    if cfg is None:
        raise HTTPException(404)
    field = {k: (form.get(k) or "") for k in retrieve.FIELD_KEYS}
    idx = index.load(key)
    res = retrieve.search(idx, field, thresholds=cfg.get("thresholds"))
    out = {"found": res.found, "reason": res.reason, "query": res.query.tokens, "debug": res.debug,
           "hits": [{"heading": " > ".join(h.chunk["heading_path"]), "link": h.chunk["link"],
                     "score": round(h.score, 3), "bm25": round(h.bm25, 1), "cosine": round(h.cosine, 2),
                     "coverage": round(h.label_coverage, 2), "text": h.chunk["text"][:300]} for h in res.hits]}
    if form.get("use_llm") in ("on", "true", "1"):
        out["answer"] = explain(key, cfg["name"], field, res, use_llm=True)
    return out


# ---------------------------------------------------------------- import / export
@router.get("/export")
def export_sites(request: Request):
    require_admin(request)
    sites = {k: {f: v[f] for f in ("name", "form_domains", "seeds", "allow", "deny", "max_pages", "thresholds",
                                   "enabled")} for k, v in get_store().list_sites().items()}
    body = yaml.safe_dump({"sites": sites}, sort_keys=False, allow_unicode=True)
    return PlainTextResponse(body, media_type="application/x-yaml",
                             headers={"Content-Disposition": 'attachment; filename="fieldscout-sites.yaml"'})


@router.post("/import", response_class=HTMLResponse)
async def import_sites(request: Request, file: UploadFile = File(...)):
    require_write(request)
    try:
        data = yaml.safe_load((await file.read()).decode("utf-8")) or {}
        sites = data["sites"]
        assert isinstance(sites, dict)
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Expected a YAML file with a top-level 'sites:' mapping (see Export).")
    store, errors, imported = get_store(), [], []
    for key, raw in sites.items():
        form = _form_from_cfg(key, normalize_site(raw or {}))
        form["enabled"] = "on" if (raw or {}).get("enabled", True) else ""
        k, cfg, errs = validate_site(form, creating=store.get_site(key) is None)
        if errs:
            errors.extend(f"{key}: {e}" for e in errs)
            continue
        store.save_site(k or key, cfg)
        imported.append(key)
    config.invalidate_sites()
    msg = f"Imported {len(imported)} site(s): {', '.join(imported) or 'none'}."
    if errors:
        msg += " Skipped: " + "; ".join(errors)
    return render(request, "admin/message.html", title="Import", message=msg)
