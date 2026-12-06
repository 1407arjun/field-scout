#!/usr/bin/env python3
"""Stdlib-only mock of the FieldScout backend for testing the extension.

    python3 extension/mock_server.py [port]     # default port 8000

Endpoints (same contract as the real backend):
  GET  /health -> {"status": "ok"}
  POST /help   -> canned response. The field label/name/placeholder picks the mode:
                  contains "nothing"  -> found=false (mode "none")
                  contains "excerpt"  -> mode "extractive"
                  otherwise           -> mode "llm"
Also serves the manual test page at http://localhost:8000/test/ (extension/test/).
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
TEST_DIR = Path(__file__).resolve().parent / "test"
ROOT = Path(__file__).resolve().parent
STATIC = {  # url path -> file
    "/test/": TEST_DIR / "form.html",
    "/test/form.html": TEST_DIR / "form.html",
    "/test/chrome_shim.js": TEST_DIR / "chrome_shim.js",
    "/test/content.js": ROOT / "content.js",
}


def canned(body: dict) -> dict:
    field = body.get("field") or {}
    text = " ".join(str(field.get(k, "")) for k in ("label", "name", "placeholder")).lower()
    label = field.get("label") or field.get("name") or "this field"
    if "nothing" in text:
        return {"found": False, "mode": "none", "site": None,
                "summary": "No documentation found for this field.",
                "format_hint": "", "example": "", "sources": []}
    mode = "extractive" if "excerpt" in text else "llm"
    return {
        "found": True,
        "mode": mode,
        "site": body.get("hostname") or "localhost",
        "summary": f"[mock] '{label}' — the short, unique name for your repository. "
                   "Use letters, digits, hyphens, underscores and periods. <b>not bold</b>",
        "format_hint": "ASCII letters, digits, '-', '_' and '.'; max 100 characters",
        "example": "my-awesome-project",
        "sources": [
            {"title": "Creating a new repository", "heading": "Repository name",
             "url": "https://docs.github.com/en/repositories/creating-and-managing-repositories/creating-a-new-repository"},
            {"title": "About repositories", "heading": "Naming", "url": "https://docs.github.com/en/repositories"},
            {"title": "Unsafe link", "heading": "should render as plain text", "url": "javascript:alert(1)"},
            {"title": "Fourth source", "heading": "should be hidden", "url": "https://example.com"},
        ],
    }


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload, ctype="application/json"):
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self._send(204, b"")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/health":
            return self._send(200, {"status": "ok"})
        if path in STATIC and STATIC[path].exists():
            ctype = "text/html; charset=utf-8" if path.endswith(("/", ".html")) else "text/javascript"
            return self._send(200, STATIC[path].read_bytes(), ctype)
        self._send(404, {"detail": "not found"})

    def do_POST(self):
        if self.path.split("?")[0] != "/help":
            return self._send(404, {"detail": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, {"detail": "invalid JSON"})
        print("POST /help field =", json.dumps(body.get("field"), ensure_ascii=False), flush=True)
        time.sleep(0.6)  # make the loading state visible
        self._send(200, canned(body))


if __name__ == "__main__":
    print(f"FieldScout mock backend on http://localhost:{PORT}  (test page: http://localhost:{PORT}/test/)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
