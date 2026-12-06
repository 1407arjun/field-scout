// Test-only stand-in for the extension APIs, so content.js can run in a normal
// page (no extension install) against mock_server.py. NOT used by the extension.
(() => {
  const params = new URLSearchParams(location.search);
  const BACKEND = params.get("backend") || location.origin;
  // Demo pages served by the real backend pretend to be on the real site (e.g. ?host=github.com).
  const HOST = params.get("host") || window.__FIELDSCOUT_DEMO_HOST || "";
  const store = { backendUrl: BACKEND, enabled: true, disabledHosts: [] };
  const api = {
    runtime: {
      id: "test-shim",
      lastError: undefined,
      sendMessage(msg, cb) {
        const req = msg.type === "help"
          ? fetch(`${BACKEND}/help`, { method: "POST", headers: { "Content-Type": "application/json" },
              body: JSON.stringify(HOST ? { ...msg.payload, hostname: HOST } : msg.payload) })
          : fetch(`${BACKEND}/health`);
        // Same response classification as background.js (sleeping server / rate limit).
        req.then(async (r) => {
          const isJson = (r.headers.get("content-type") || "").includes("application/json");
          if (r.status === 429) return cb({ ok: false, code: "rate_limited", error: "Too many requests from your network. Try again in a few minutes." });
          if ([502, 503, 504].includes(r.status) || (r.ok && !isJson)) return cb({ ok: false, code: "waking", error: "The FieldScout server is waking up" });
          if (!r.ok) return cb({ ok: false, code: "http", error: `Backend returned HTTP ${r.status}` });
          cb({ ok: true, data: await r.json() });
        }, (e) => cb({ ok: false, code: "network", error: String(e.message || e) }));
      },
    },
    storage: {
      sync: { get: (d) => Promise.resolve({ ...d, ...store }) },
      onChanged: { addListener() {} },
    },
  };
  window.chrome = Object.assign(window.chrome || {}, api);
})();
