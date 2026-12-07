"""Per-client rate limiting for the public /help endpoint and the admin login.

With the Postgres store (cloud), counts live in the database (fixed windows), so every serverless
instance enforces the same limit. Locally (file store) they're kept in memory (sliding window).
If the database can't be reached, the in-memory counter is used for that request.
Client identity: the X-Forwarded-For entry added by the outermost trusted proxy, i.e. the
PROXY_HOPS-th entry from the right (default 1 = right-most), falling back to the socket address.
Entries further left are client-controlled and ignored.
"""
import hashlib
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from . import config

_hits = defaultdict(deque)   # (bucket, client) -> timestamps
_lock = threading.Lock()


def client_id(request: Request) -> str:
    xff = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if xff:
        return xff[-min(max(config.PROXY_HOPS, 1), len(xff))]
    return request.client.host if request.client else "unknown"


def _hashed(client: str) -> str:
    # Store a salted hash, not the IP address.
    return hashlib.sha256(f"{config.SESSION_SECRET}|{client}".encode()).hexdigest()[:32]


def allow(bucket: str, client: str, limit: int, window: float, now: float = None) -> bool:
    now = time.time() if now is None else now
    from .store import get_store
    store = get_store()
    if store.shared_rate_limits:
        try:
            return store.rate_hit(bucket, _hashed(client), int(now // window * window)) <= limit
        except Exception:  # noqa: BLE001 - never fail a request because the counter is unavailable
            pass
    return _allow_local(bucket, client, limit, window, now)


def _allow_local(bucket: str, client: str, limit: int, window: float, now: float) -> bool:
    with _lock:
        q = _hits[(bucket, client)]
        while q and q[0] <= now - window:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True


def check(request: Request, llm: bool) -> None:
    """Raise HTTP 429 when the client is over its limit for this kind of request."""
    bucket, (limit, window) = ("llm", config.RATE_LIMIT_LLM) if llm else ("fast", config.RATE_LIMIT_FAST)
    if not allow(bucket, client_id(request), limit, window):
        raise HTTPException(status_code=429, detail="Too many requests, try again shortly.",
                            headers={"Retry-After": str(int(window))})


def reset() -> None:
    with _lock:
        _hits.clear()
