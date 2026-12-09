"""Central configuration: paths, env vars, retrieval thresholds."""
import os
import threading
import time
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

DATA_DIR = Path(os.getenv("FORMHELP_DATA_DIR", ROOT / "data"))
SITES_FILE = Path(__file__).with_name("sites.yaml")

ILLINOIS_CHAT_URL = os.getenv("ILLINOIS_CHAT_URL", "https://chat.illinois.edu/api/chat-api/chat")
ILLINOIS_CHAT_API_KEY = os.getenv("ILLINOIS_CHAT_API_KEY", "")
ILLINOIS_CHAT_COURSE = os.getenv("ILLINOIS_CHAT_COURSE", "")
ILLINOIS_CHAT_MODEL = os.getenv("ILLINOIS_CHAT_MODEL", "qwen3:32b")
LLM_TIMEOUT_S = float(os.getenv("LLM_TIMEOUT_S", "60"))
# Evaluation only: relevance labels and the LLM-as-judge use a different model family than the one that writes
# the answers, so the system is not grading its own output. Must be enabled for the course on uiuc.chat.
EVAL_MODEL = os.getenv("EVAL_MODEL", "gpt-oss:120b")

EMBED_MODEL = os.getenv("EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
# "onnx" (default): the same MiniLM model via ONNX Runtime, no torch (see app/encoder.py).
# "sentence-transformers": the original torch pipeline.
EMBED_BACKEND = os.getenv("EMBED_BACKEND", "onnx")

# Shared deployment (see README "Cloud deployment"). Unset DATABASE_URL = local file store under DATA_DIR.
DATABASE_URL = os.getenv("DATABASE_URL", "")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
SESSION_SECRET = os.getenv("SESSION_SECRET", "")
SECURE_COOKIES = os.getenv("SECURE_COOKIES", "1" if os.getenv("VERCEL") else "0") == "1"  # HTTPS-only cookie; on by default on Vercel

# Where admin refresh jobs run. "thread": a background thread in this server (local development).
# "github": a GitHub Actions workflow (.github/workflows/refresh.yml) - used on Vercel, where a function
# can't keep working after it responds and is capped at 300 s.
ON_VERCEL = bool(os.getenv("VERCEL"))
JOB_RUNNER = os.getenv("JOB_RUNNER", "github" if ON_VERCEL else "thread")
GITHUB_REPO = os.getenv("GITHUB_REPO", "")                   # "owner/name"
GH_DISPATCH_TOKEN = os.getenv("GH_DISPATCH_TOKEN", "")       # fine-grained token: Actions read and write
GITHUB_REF = os.getenv("GITHUB_REF_NAME_FOR_JOBS", "main")   # branch the workflow runs from
GITHUB_WORKFLOW = os.getenv("GITHUB_WORKFLOW_FILE", "refresh.yml")
JOB_STALE_MINUTES = float(os.getenv("JOB_STALE_MINUTES", "120"))  # queued/running longer than this = dead

# Per-IP rate limits for the public /help endpoint: (requests, window seconds).
RATE_LIMIT_LLM = (int(os.getenv("RATE_LIMIT_LLM_N", "20")), float(os.getenv("RATE_LIMIT_LLM_WINDOW", "600")))
RATE_LIMIT_FAST = (int(os.getenv("RATE_LIMIT_FAST_N", "120")), float(os.getenv("RATE_LIMIT_FAST_WINDOW", "60")))
MAX_CONCURRENT_LLM = int(os.getenv("MAX_CONCURRENT_LLM", "4"))
# How many trusted proxies append to X-Forwarded-For in front of the app (client = Nth entry from the right).
PROXY_HOPS = int(os.getenv("PROXY_HOPS", "1"))

# Retrieval defaults (per-site overrides live in sites.yaml under `thresholds`).
TOP_K = 5
PASSAGES_TO_LLM = 4
RRF_K = 60
# hybrid = (1 - w) * BM25/max(BM25) + w * cosine. Chosen on the eval set (eval/run_retrieval_eval.py);
# equal-weight RRF was worse than BM25 alone because MiniLM is weak on short field labels.
HYBRID_DENSE_WEIGHT = 0.5
# "Not found" gate, tuned with `run_retrieval_eval.py --tune` (balanced accuracy on the labeled fields).
DEFAULT_MIN_BM25 = 15.0           # raw BM25 score of the top hit
DEFAULT_MIN_LABEL_COVERAGE = 0.67  # fraction of label terms present in the best top-k hit
DEFAULT_MIN_COSINE = 0.65         # dense similarity of the top hit


_SITES_CACHE = {"at": 0.0, "sites": None}
_SITES_TTL_S = 5.0
_sites_lock = threading.Lock()


def load_sites(fresh: bool = False) -> dict:
    """All configured sites from the store (cached for a few seconds; the store may be a remote database)."""
    from .store import get_store
    with _sites_lock:
        if fresh or _SITES_CACHE["sites"] is None or time.time() - _SITES_CACHE["at"] > _SITES_TTL_S:
            _SITES_CACHE["sites"] = get_store().list_sites()
            _SITES_CACHE["at"] = time.time()
        return _SITES_CACHE["sites"]


def invalidate_sites() -> None:
    with _sites_lock:
        _SITES_CACHE["sites"] = None


def load_seed_sites() -> dict:
    """Site configs from the bundled sites.yaml (used to seed a new store)."""
    with open(SITES_FILE) as f:
        return yaml.safe_load(f)["sites"]


def site_dir(site: str) -> Path:
    return DATA_DIR / site


def site_for_hostname(hostname: str, sites: dict = None):
    """Map a form page's hostname to a configured site key (or None)."""
    sites = sites if sites is not None else load_sites()
    hostname = (hostname or "").lower().split(":")[0]
    for key, cfg in sites.items():
        if not cfg.get("enabled", True):
            continue
        for d in cfg.get("form_domains", []):
            if hostname == d or hostname.endswith("." + d):
                return key
    return None
