"""A tiny in-memory documentation website served through httpx.MockTransport."""
import hashlib

import httpx


def page(title, sections, links=()):
    body = "".join(f'<h2 id="{h.lower().replace(" ", "-")}">{h}</h2><p>{t}</p>' for h, t in sections)
    nav = "".join(f'<a href="{l}">link</a>' for l in links)
    return f"<html><head><title>{title}</title></head><body><main><h1>{title}</h1>{body}{nav}</main></body></html>"


class FakeSite:
    def __init__(self, pages):
        self.pages = dict(pages)     # url -> html
        self.requests = []

    def etag(self, url):
        return '"' + hashlib.md5(self.pages[url].encode()).hexdigest() + '"'

    def handler(self, request: httpx.Request):
        url = str(request.url)
        self.requests.append((url, request.headers.get("if-none-match")))
        if url.endswith("/robots.txt"):
            return httpx.Response(404)
        if url not in self.pages:
            return httpx.Response(404, text="not found")
        tag = self.etag(url)
        if request.headers.get("if-none-match") == tag:
            return httpx.Response(304, headers={"etag": tag})
        return httpx.Response(200, text=self.pages[url], headers={"content-type": "text/html", "etag": tag})

    def client(self):
        from app.crawl import make_client
        return make_client(transport=httpx.MockTransport(self.handler))
