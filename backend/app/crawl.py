"""Polite breadth-first documentation crawler (generator).

Iterating a `CrawlRun` yields one `Fetched` per URL visited; afterwards `run.complete` says whether
the frontier was exhausted (True) or the crawl stopped at max_pages / on request (False). It respects robots.txt, stays inside the
site's `allow` prefixes (minus `deny` patterns), waits `delay` seconds between requests, and
stops at `max_pages`.

Incremental mode: pass `known` (url -> stored page dict). Requests then carry If-None-Match /
If-Modified-Since, and a 304 reply is expanded using the page's stored links, so the crawl can
continue through unchanged pages without downloading them.
"""
import time
import urllib.robotparser
from collections import deque
from dataclasses import dataclass, field
from typing import Iterator, List, Optional
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

USER_AGENT = "FieldScoutCrawler/0.3 (+https://github.com/1407arjun/field-scout; low-rate documentation crawler)"


@dataclass
class Fetched:
    url: str
    kind: str                       # "ok" | "not_modified" | "gone" | "error" | "skipped"
    http_status: Optional[int] = None
    html: Optional[str] = None
    etag: Optional[str] = None
    last_modified: Optional[str] = None
    links: List[str] = field(default_factory=list)
    error: Optional[str] = None


def normalize(url: str) -> str:
    url, _ = urldefrag(url)
    p = urlparse(url)
    path = p.path or "/"
    return f"{p.scheme}://{p.netloc.lower()}{path}" + (f"?{p.query}" if p.query else "")


def in_scope(url: str, allow, deny) -> bool:
    if any(d and d in url for d in deny or []):
        return False
    return any(url.startswith(a.rstrip("/")) for a in allow or [])


def extract_links(html: str, base_url: str, allow, deny) -> List[str]:
    """In-scope absolute links on a page, de-duplicated, in document order."""
    soup = BeautifulSoup(html, "lxml")
    out = []
    for a in soup.find_all("a", href=True):
        nxt = normalize(urljoin(base_url, a["href"]))
        if nxt.startswith("http") and in_scope(nxt, allow, deny):
            out.append(nxt)
    return list(dict.fromkeys(out))


class Robots:
    def __init__(self, client: httpx.Client):
        self.client = client
        self.cache = {}

    def ok(self, url: str) -> bool:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self.cache:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.client.get(base + "/robots.txt", timeout=15)
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
            except httpx.HTTPError:
                rp.parse([])
            self.cache[base] = rp
        return self.cache[base].can_fetch(USER_AGENT, url)


def make_client(transport: Optional[httpx.BaseTransport] = None) -> httpx.Client:
    return httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=20, transport=transport)


def fetch(client: httpx.Client, url: str, known: Optional[dict] = None) -> Fetched:
    """One GET, conditional when validators from a previous fetch are available."""
    headers = {}
    if known:
        if known.get("etag"):
            headers["If-None-Match"] = known["etag"]
        if known.get("last_modified"):
            headers["If-Modified-Since"] = known["last_modified"]
    try:
        r = client.get(url, headers=headers)
    except httpx.HTTPError as e:
        return Fetched(url, "error", error=str(e) or e.__class__.__name__)
    if r.status_code == 304:
        return Fetched(url, "not_modified", 304, etag=known.get("etag"), last_modified=known.get("last_modified"))
    if r.status_code in (404, 410):
        return Fetched(url, "gone", r.status_code)
    if r.status_code != 200:
        return Fetched(url, "error", r.status_code, error=f"HTTP {r.status_code}")
    if "text/html" not in r.headers.get("content-type", ""):
        return Fetched(url, "skipped", r.status_code, error="not HTML")
    final = normalize(str(r.url))
    return Fetched(final, "ok", 200, html=r.text, etag=r.headers.get("etag"),
                   last_modified=r.headers.get("last-modified"))


class CrawlRun:
    def __init__(self, cfg, known=None, max_pages=None, delay=0.5, client=None, should_stop=None):
        self.cfg = cfg
        self.known = known or {}
        self.max_pages = max_pages or cfg.get("max_pages") or 300
        self.delay = delay
        self.client = client
        self.should_stop = should_stop
        self.complete = False
        self.visited = set()

    def __iter__(self) -> Iterator[Fetched]:
        allow, deny = self.cfg.get("allow", []), self.cfg.get("deny", [])
        own_client = self.client is None
        client = self.client or make_client()
        try:
            robots = Robots(client)
            queue = deque(normalize(s) for s in self.cfg.get("seeds", []))
            counted = 0
            while queue:
                if counted >= self.max_pages or (self.should_stop and self.should_stop()):
                    return
                url = queue.popleft()
                if url in self.visited:
                    continue
                self.visited.add(url)
                if not robots.ok(url):
                    continue
                f = fetch(client, url, self.known.get(url))
                if f.kind == "ok":
                    if f.url != url:  # redirect
                        if f.url in self.visited or not in_scope(f.url, allow, deny):
                            continue
                        self.visited.add(f.url)
                    f.links = extract_links(f.html, f.url, allow, deny)
                elif f.kind == "not_modified":
                    f.links = list(self.known.get(url, {}).get("links") or [])
                counted += 1
                yield f
                for nxt in f.links:
                    if nxt not in self.visited:
                        queue.append(nxt)
                if self.delay:
                    time.sleep(self.delay)
            self.complete = True
        finally:
            if own_client:
                client.close()
