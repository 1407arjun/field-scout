// Service worker: performs all backend requests so content scripts don't hit
// mixed-content / CORS restrictions on https pages.
importScripts("config.js");
const DEFAULT_SETTINGS = { backendUrl: self.FIELDSCOUT_DEFAULT_BACKEND || "http://localhost:8000", enabled: true, disabledHosts: [] };
const TIMEOUT_MS = 60000; // LLM answers can be slow

async function getSettings() {
  const s = await chrome.storage.sync.get(DEFAULT_SETTINGS);
  s.backendUrl = String(s.backendUrl || DEFAULT_SETTINGS.backendUrl).replace(/\/+$/, "");
  return s;
}

class BackendError extends Error {
  constructor(message, code) { super(message); this.code = code; }
}

// A cold or restarting server can answer with an HTML page or 502/503/504 instead of JSON.
async function fetchJson(url, options = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), options.timeout || TIMEOUT_MS);
  try {
    const res = await fetch(url, { ...options, signal: ctrl.signal });
    if (res.status === 429) throw new BackendError("Too many requests from your network. Try again in a few minutes.", "rate_limited");
    const isJson = (res.headers.get("content-type") || "").includes("application/json");
    if ([502, 503, 504].includes(res.status) || (res.ok && !isJson)) {
      throw new BackendError("The FieldScout server is starting", "waking");
    }
    if (!res.ok) throw new BackendError(`The server returned HTTP ${res.status}`, "http");
    return await res.json();
  } catch (e) {
    if (e.name === "AbortError") throw new BackendError("The request timed out", "timeout");
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  (async () => {
    try {
      const { backendUrl } = await getSettings();
      // Only the hosted backend is granted at install; others are granted from the options page.
      let origin = "";
      try { origin = new URL(backendUrl).origin; } catch (_) { /* fall through to the fetch error */ }
      if (origin && !(await chrome.permissions.contains({ origins: [origin + "/*"] }))) {
        throw new BackendError(`FieldScout doesn't have permission to connect to ${origin}. Save the server URL again in FieldScout options`, "permission");
      }
      if (msg && msg.type === "help") {
        const data = await fetchJson(`${backendUrl}/help`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(msg.payload),
        });
        sendResponse({ ok: true, data });
      } else if (msg && msg.type === "health") {
        const data = await fetchJson(`${backendUrl}/health`, { timeout: 5000 });
        sendResponse({ ok: true, data });
      } else {
        sendResponse({ ok: false, error: "Unknown message type" });
      }
    } catch (e) {
      sendResponse({ ok: false, error: String((e && e.message) || e), code: (e && e.code) || "network" });
    }
  })();
  return true; // keep the channel open for the async response
});

// Toolbar icon opens the options page.
chrome.action.onClicked.addListener(() => chrome.runtime.openOptionsPage());
