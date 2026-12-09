// FieldScout content script: shows a "?" badge next to the focused form field and a
// documentation-grounded help popup (rendered inside a Shadow DOM host).
(() => {
  "use strict";
  // DOM marker (visible across extension/page worlds) prevents double injection.
  if (window.__fieldScoutLoaded || document.documentElement.hasAttribute("data-fieldscout")) return;
  window.__fieldScoutLoaded = true;
  document.documentElement.setAttribute("data-fieldscout", "1");

  const DEFAULTS = { backendUrl: self.FIELDSCOUT_DEFAULT_BACKEND || "http://localhost:8000", enabled: true, disabledHosts: [] };
  const WAKE_RETRY_MS = 8000;   // a sleeping server usually starts within ~1 minute
  const WAKE_MAX_TRIES = 15;
  const SKIP_INPUT_TYPES = new Set(["hidden", "submit", "button", "reset", "image", "file"]);
  const MAX_TEXT = 300;
  const POPUP_WIDTH = 340;
  const GAP = 8;

  let settings = { ...DEFAULTS };
  let activeField = null; // field the badge is attached to
  let popupField = null; // field the popup is showing help for
  let hideBadgeTimer = null;
  let rafPending = false;
  const cache = new Map(); // key -> response data (successful responses only)
  const inflight = new Map(); // key -> Promise

  // ---------------------------------------------------------------- settings
  function hostDisabled(host) {
    host = (host || "").toLowerCase();
    return (settings.disabledHosts || []).some((h) => h && (host === h || host.endsWith("." + h)));
  }
  function isActive() {
    return settings.enabled && !hostDisabled(location.hostname);
  }
  try {
    chrome.storage.sync.get(DEFAULTS).then((s) => {
      settings = { ...DEFAULTS, ...s };
      if (isActive()) maybeAttach(deepActiveElement());
    });
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== "sync") return;
      for (const [k, v] of Object.entries(changes)) settings[k] = v.newValue;
      if (!isActive()) { closePopup(); hideBadge(); }
    });
  } catch (_) { /* storage unavailable; keep defaults */ }

  // ---------------------------------------------------------------- field detection
  // Keep in sync with eval/field_context.py (the offline evaluation uses the same rules).
  function isEligible(el) {
    if (!el || el.nodeType !== 1 || el.disabled) return false;
    const tag = el.tagName;
    if (tag !== "SELECT" && tag !== "TEXTAREA" && tag !== "INPUT") return false;
    const type = tag === "INPUT" ? (el.getAttribute("type") || "text").toLowerCase() : "";
    if (SKIP_INPUT_TYPES.has(type) || type === "search") return false;
    if (el.getAttribute("aria-hidden") === "true") return false;
    // Honeypots are taken out of the tab order; real radios/checkboxes sometimes are too.
    if (el.getAttribute("tabindex") === "-1" && type !== "radio" && type !== "checkbox") return false;
    // Site chrome (search boxes, language pickers) is not the form the user is filling in.
    if (el.closest("header, nav, footer, [role=search]")) return false;
    return true;
  }
  function deepActiveElement() {
    let el = document.activeElement;
    while (el && el.shadowRoot && el.shadowRoot.activeElement) el = el.shadowRoot.activeElement;
    return el;
  }

  // ---------------------------------------------------------------- context extraction
  const clean = (s, max = MAX_TEXT) => {
    s = String(s || "").replace(/\s+/g, " ").trim();
    return s.length > max ? s.slice(0, max - 1) + "…" : s;
  };
  // Text of a node, excluding nested form controls (e.g. <option>s inside a wrapping label).
  function textOf(node) {
    if (!node) return "";
    const clone = node.cloneNode(true);
    clone.querySelectorAll && clone.querySelectorAll("input,select,textarea,button,script,style,svg").forEach((n) => n.remove());
    return clean(clone.textContent);
  }
  function textByIds(el, attr) {
    const ids = (el.getAttribute(attr) || "").split(/\s+/).filter(Boolean);
    const root = el.getRootNode();
    return clean(ids.map((id) => textOf((root.getElementById ? root : document).getElementById(id))).filter(Boolean).join(" "));
  }
  function precedingText(el) {
    // Walk back through previous siblings, then up to a few ancestor levels.
    let node = el;
    for (let depth = 0; depth < 4 && node; depth++) {
      let sib = node.previousSibling;
      while (sib) {
        if (sib.nodeType === 3 && sib.textContent.trim()) return clean(sib.textContent, 120);
        // A heading is the section title, not this field's label.
        if (sib.nodeType === 1 && /^H[1-6]$/.test(sib.tagName)) return "";
        if (sib.nodeType === 1 && !/^(SCRIPT|STYLE)$/.test(sib.tagName)) {
          const t = textOf(sib);
          if (t) return clean(t, 120);
        }
        sib = sib.previousSibling;
      }
      node = node.parentElement;
      if (!node || node === document.body || /^(FORM|FIELDSET)$/.test(node.tagName)) break;
    }
    return "";
  }
  function radioLegend(el) {
    if ((el.getAttribute("type") || "").toLowerCase() !== "radio") return "";
    const fs = el.closest("fieldset");
    const legend = fs && fs.querySelector(":scope > legend");
    return legend ? textOf(legend) : "";
  }
  function getLabel(el) {
    // A radio group is one question: its legend is the label, not the individual option.
    const legend = radioLegend(el);
    if (legend) return legend;
    if (el.labels && el.labels.length) {
      const t = clean(Array.from(el.labels).map(textOf).join(" "));
      if (t) return t;
    }
    if (el.id) {
      try {
        const l = el.getRootNode().querySelector(`label[for="${CSS.escape(el.id)}"]`);
        if (l && textOf(l)) return textOf(l);
      } catch (_) {}
    }
    const wrap = el.closest("label");
    if (wrap && textOf(wrap)) return textOf(wrap);
    if (el.getAttribute("aria-label")) return clean(el.getAttribute("aria-label"));
    const lb = textByIds(el, "aria-labelledby");
    if (lb) return lb;
    return precedingText(el);
  }
  function getSection(el) {
    const fs = el.closest("fieldset");
    const legend = fs && fs.querySelector(":scope > legend");
    if (legend && textOf(legend) && !radioLegend(el)) return textOf(legend);
    // Last h1–h4 that precedes the field in document order.
    const heads = document.querySelectorAll("h1,h2,h3,h4");
    let best = "";
    for (const h of heads) {
      if (h.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) {
        const t = textOf(h);
        if (t) best = t;
      } else break;
    }
    return clean(best, 150);
  }
  function extractContext(el) {
    return {
      label: getLabel(el),
      placeholder: clean(el.getAttribute("placeholder")),
      name: clean(el.getAttribute("name"), 120),
      id: clean(el.id, 120),
      type: el.tagName === "INPUT" ? (el.getAttribute("type") || "text").toLowerCase() : el.tagName.toLowerCase(),
      describedby: textByIds(el, "aria-describedby"),
      section: getSection(el),
      page_title: clean(document.title, 200),
    };
  }
  function cacheKey(field) {
    const k = (field.type === "radio" ? field.name : field.id || field.name) || field.label || field.placeholder || "";
    return `${location.hostname}${location.pathname}::${field.type}::${k}`;
  }

  // ---------------------------------------------------------------- shadow DOM UI
  const host = document.createElement("fieldscout-root");
  host.style.cssText = "all:initial;position:fixed;top:0;left:0;width:0;height:0;z-index:2147483647;";
  const shadow = host.attachShadow({ mode: "open" });
  const style = document.createElement("style");
  style.textContent = CSS_TEXT();
  shadow.appendChild(style);

  const badge = document.createElement("button");
  badge.className = "badge";
  badge.type = "button";
  badge.textContent = "?";
  badge.title = "Show documentation help (Alt+/)";
  badge.setAttribute("aria-label", "Show documentation help for this field");
  badge.hidden = true;
  shadow.appendChild(badge);

  const popup = document.createElement("div");
  popup.className = "popup";
  popup.setAttribute("role", "dialog");
  popup.setAttribute("aria-label", "Field documentation help");
  popup.hidden = true;
  shadow.appendChild(popup);

  function ensureHost() {
    if (!host.isConnected) (document.documentElement || document.body).appendChild(host);
  }

  // Keep focus on the field when clicking the badge.
  badge.addEventListener("mousedown", (e) => e.preventDefault());
  badge.addEventListener("click", (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (!activeField) return;
    if (!popup.hidden && popupField === activeField) closePopup();
    else openPopup(activeField);
  });
  badge.addEventListener("mouseenter", () => clearTimeout(hideBadgeTimer));

  function showBadge(el) {
    ensureHost();
    clearTimeout(hideBadgeTimer);
    activeField = el;
    badge.hidden = false;
    reposition();
  }
  function hideBadge() {
    badge.hidden = true;
    activeField = null;
  }

  // ---------------------------------------------------------------- positioning
  function visibleRect(el) {
    if (!el || !el.isConnected) return null;
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return null;
    if (r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) return null;
    return r;
  }
  function reposition() {
    rafPending = false;
    if (activeField) {
      const r = visibleRect(activeField);
      if (!r) badge.style.visibility = "hidden";
      else {
        badge.style.visibility = "visible";
        const size = 20;
        let left = r.right + 4;
        if (left + size > innerWidth - 2) left = r.right - size - 4; // no room: overlay inside right edge
        badge.style.left = `${Math.round(left)}px`;
        badge.style.top = `${Math.round(r.top + (r.height - size) / 2)}px`;
      }
    }
    if (!popup.hidden && popupField) {
      const r = visibleRect(popupField);
      if (!r) { popup.style.visibility = "hidden"; return; }
      popup.style.visibility = "visible";
      const w = Math.min(POPUP_WIDTH, innerWidth - 2 * GAP);
      popup.style.width = `${w}px`;
      const ph = popup.offsetHeight || 160;
      let left, top;
      if (r.right + 28 + w + GAP <= innerWidth) { // right of the field (past the badge)
        left = r.right + 28; top = r.top;
      } else if (r.left - w - GAP >= 0) { // left of the field
        left = r.left - w - GAP; top = r.top;
      } else { // below (or above if no room)
        left = Math.min(Math.max(GAP, r.left), innerWidth - w - GAP);
        top = r.bottom + GAP;
        if (top + ph > innerHeight - GAP && r.top - ph - GAP >= 0) top = r.top - ph - GAP;
      }
      top = Math.max(GAP, Math.min(top, innerHeight - ph - GAP));
      popup.style.left = `${Math.round(left)}px`;
      popup.style.top = `${Math.round(top)}px`;
    }
  }
  function scheduleReposition() {
    if (!rafPending) { rafPending = true; requestAnimationFrame(reposition); }
  }
  addEventListener("scroll", scheduleReposition, { capture: true, passive: true });
  addEventListener("resize", scheduleReposition, { passive: true });

  // ---------------------------------------------------------------- events
  document.addEventListener("focusin", (e) => {
    if (!isActive()) return;
    const el = e.composedPath ? e.composedPath()[0] : e.target;
    if (el === host || el.getRootNode() === shadow) return;
    if (!isEligible(el)) { // focus moved to something without help: tidy up
      if (el !== popupField) closePopup();
      if (el !== activeField) hideBadge();
      return;
    }
    maybeAttach(el);
  }, true);
  function maybeAttach(el) {
    if (!isActive() || !isEligible(el)) return;
    if (popupField && popupField !== el) closePopup();
    showBadge(el);
  }
  document.addEventListener("focusout", (e) => {
    const el = e.composedPath ? e.composedPath()[0] : e.target;
    if (el !== activeField) return;
    clearTimeout(hideBadgeTimer);
    hideBadgeTimer = setTimeout(() => {
      if (popup.hidden && deepActiveElement() !== activeField) hideBadge();
    }, 250);
  }, true);
  // Close on outside click.
  document.addEventListener("pointerdown", (e) => {
    if (popup.hidden) return;
    const path = e.composedPath();
    if (path.includes(host) || path.includes(popupField)) return;
    closePopup();
    if (deepActiveElement() !== activeField) hideBadge();
  }, true);
  // Escape closes; Alt+/ toggles help for the focused field.
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !popup.hidden) {
      const f = popupField;
      closePopup();
      if (f && f.isConnected) f.focus();
      e.stopPropagation();
    } else if (e.altKey && e.code === "Slash" && activeField && isActive()) {
      e.preventDefault();
      if (!popup.hidden) closePopup(); else openPopup(activeField);
    }
  }, true);
  // If the attached field is removed from the page, clean up.
  new MutationObserver(() => {
    if (activeField && !activeField.isConnected) hideBadge();
    if (popupField && !popupField.isConnected) closePopup();
  }).observe(document.documentElement, { childList: true, subtree: true });

  // ---------------------------------------------------------------- backend
  function sendMessage(msg) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(msg, (res) => {
          const err = chrome.runtime.lastError;
          if (err) resolve({ ok: false, error: err.message });
          else resolve(res || { ok: false, error: "No response from the extension" });
        });
      } catch (e) {
        resolve({ ok: false, error: "FieldScout was updated or reloaded. Refresh this page to use it" });
      }
    });
  }
  // useLlm=false asks the backend for a fast extractive answer (retrieval only, ~100 ms);
  // useLlm=true waits for the LLM-written summary (can take 15–30 s on a cache miss).
  function requestHelp(field, useLlm = true) {
    const key = cacheKey(field) + (useLlm ? "" : "::fast");
    if (cache.has(key)) return Promise.resolve({ ok: true, data: cache.get(key) });
    if (inflight.has(key)) return inflight.get(key);
    // Origin + path only: query strings and fragments can carry tokens, emails or other personal data.
    const payload = { page_url: location.origin + location.pathname, hostname: location.hostname, field, use_llm: useLlm };
    const p = sendMessage({ type: "help", payload }).then((res) => {
      inflight.delete(key);
      if (res && res.ok && res.data && typeof res.data === "object") cache.set(key, res.data);
      return res;
    });
    inflight.set(key, p);
    return p;
  }

  // ---------------------------------------------------------------- popup rendering (no innerHTML)
  function h(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = String(text);
    return n;
  }
  function safeUrl(u) {
    try {
      const url = new URL(String(u), location.href);
      return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
    } catch (_) { return null; }
  }
  function header(title, pill) {
    const head = h("div", "head");
    head.appendChild(h("div", "title", title || "Field help"));
    if (pill) head.appendChild(h("span", `pill ${pill.cls}`, pill.text));
    const close = h("button", "close", "×");
    close.type = "button";
    close.setAttribute("aria-label", "Close");
    close.addEventListener("click", () => { const f = popupField; closePopup(); if (f) f.focus(); });
    head.appendChild(close);
    return head;
  }
  function renderLoading(field, message = "Searching the site's documentation…") {
    popup.replaceChildren(header(field.label || field.placeholder || field.name));
    const body = h("div", "body loading");
    body.appendChild(h("span", "spinner"));
    body.appendChild(h("span", null, message));
    popup.appendChild(body);
  }
  function renderError(field, message, retry, code) {
    const limited = code === "rate_limited";
    popup.replaceChildren(header(field.label || field.placeholder || field.name,
      limited ? { cls: "none", text: "Busy" } : { cls: "err", text: "Can't connect" }));
    const body = h("div", "body");
    if (limited) {
      body.appendChild(h("p", "muted", message || "Too many requests. Try again in a few minutes."));
    } else {
      body.appendChild(h("p", "error", "Couldn't connect to the FieldScout server."));
      body.appendChild(h("p", "muted", `${message || "Unknown error"}. If this keeps happening, check the server URL in FieldScout options.`));
    }
    const btn = h("button", "retry", "Retry");
    btn.type = "button";
    btn.addEventListener("click", retry);
    body.appendChild(btn);
    popup.appendChild(body);
  }
  function renderResult(field, d) {
    const found = !!d.found && d.mode !== "none";
    const pill = !found ? { cls: "none", text: "Not documented" }
      : d.mode === "llm" ? { cls: "llm", text: "From the docs" }
      : { cls: "extractive", text: "Excerpts" };
    popup.replaceChildren(header(field.label || field.placeholder || field.name, pill));
    const body = h("div", "body");
    if (!found) {
      body.appendChild(h("p", "muted", d.summary ? String(d.summary)
        : "This site's documentation doesn't cover this field."));
    } else {
      if (d.summary) body.appendChild(h("p", "summary", d.summary));
      if (d.format_hint) {
        const row = h("div", "kv");
        row.appendChild(h("span", "k", "Format"));
        row.appendChild(h("span", "v", d.format_hint));
        body.appendChild(row);
      }
      if (d.example) {
        const row = h("div", "kv");
        row.appendChild(h("span", "k", "Example"));
        row.appendChild(h("code", "v", d.example));
        body.appendChild(row);
      }
    }
    const sources = Array.isArray(d.sources) ? d.sources.slice(0, 3) : [];
    if (found && sources.length) {
      const wrap = h("div", "sources");
      wrap.appendChild(h("div", "k", "Sources"));
      const ul = h("ul");
      for (const s of sources) {
        if (!s || typeof s !== "object") continue;
        const li = h("li");
        const label = [s.title, s.heading].filter(Boolean).join(" › ") || s.url || "Source";
        const href = safeUrl(s.url);
        if (href) {
          const a = h("a", null, label);
          a.href = href;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          li.appendChild(a);
        } else li.appendChild(h("span", null, label));
        ul.appendChild(li);
      }
      wrap.appendChild(ul);
      body.appendChild(wrap);
    }
    popup.appendChild(body);
  }

  let requestSeq = 0;
  function openPopup(el) {
    ensureHost();
    popupField = el;
    const field = extractContext(el);
    popup.hidden = false;
    badge.classList.add("open");
    const seq = ++requestSeq;
    let wakeTries = 0;
    const run = () => {
      const stale = () => seq !== requestSeq || popup.hidden;
      const full = cache.get(cacheKey(field));
      if (full) { renderResult(field, full); reposition(); return; }
      renderLoading(field);
      reposition();
      let finalShown = false;
      // Fast retrieval-only lookup, not shown to the user. If nothing is found, say so right away
      // instead of waiting for the LLM; otherwise keep the spinner (with updated text) until the summary arrives.
      requestHelp(field, false).then((fast) => {
        if (stale() || finalShown) return;
        if (fast && fast.code === "waking") return; // handled by the main request below
        if (fast && fast.ok && fast.data && fast.data.found) renderLoading(field, "Summarizing the documentation…");
        else if (fast && fast.ok) { finalShown = true; renderResult(field, fast.data); }
        reposition();
      });
      // LLM summary: the only answer the user sees (unless the LLM call fails).
      requestHelp(field, true).then((res) => {
        if (stale()) return;
        finalShown = true;
        if (res && res.ok) renderResult(field, res.data);
        else if (res && res.code === "waking" && wakeTries < WAKE_MAX_TRIES) {
          // The shared server sleeps when idle; keep the spinner and retry until it is up.
          wakeTries++;
          finalShown = false;
          renderLoading(field, "The FieldScout server is starting. This can take up to a minute…");
          setTimeout(() => { if (!stale()) run(); }, WAKE_RETRY_MS);
          return;
        } else {
          const fast = cache.get(cacheKey(field) + "::fast");
          if (fast && fast.found) renderResult(field, fast); // keep excerpts if the LLM call failed
          else renderError(field, res && res.error, () => { wakeTries = 0; run(); }, res && res.code);
        }
        reposition();
      });
    };
    run();
  }
  function closePopup() {
    requestSeq++;
    popup.hidden = true;
    popup.replaceChildren();
    popupField = null;
    badge.classList.remove("open");
  }

  // Handle a field that was focused before this script loaded (e.g. autofocus).
  if (isActive()) maybeAttach(deepActiveElement());

  // ---------------------------------------------------------------- styles
  function CSS_TEXT() {
    return `
:host { all: initial; }
* { box-sizing: border-box; }
.badge {
  position: fixed; width: 20px; height: 20px; padding: 0; margin: 0;
  border: none; border-radius: 50%; background: #185fa5; color: #fff;
  font: 700 13px/20px system-ui, -apple-system, "Segoe UI", sans-serif; text-align: center;
  cursor: pointer; box-shadow: 0 1px 3px rgba(0,0,0,.3); opacity: .85;
}
.badge:hover, .badge.open { opacity: 1; background: #134d87; }
.badge:focus-visible { outline: 2px solid #134d87; outline-offset: 2px; }
.badge[hidden], .popup[hidden] { display: none; }
.popup {
  position: fixed; max-height: min(420px, calc(100vh - 16px)); overflow: auto;
  background: #fff; color: #1f2328; border: 1px solid #d0d7de; border-radius: 10px;
  box-shadow: 0 8px 24px rgba(31,35,40,.18);
  font: 13px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; text-align: left;
}
.head { display: flex; align-items: center; gap: 8px; padding: 10px 12px 8px; border-bottom: 1px solid #eaeef2; }
.title { flex: 1; font-weight: 600; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pill { flex: none; font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 999px; white-space: nowrap; }
.pill.llm { background: #dafbe1; color: #116329; }
.pill.extractive { background: #e6f1fb; color: #185fa5; }
.pill.none { background: #eaeef2; color: #57606a; }
.pill.err { background: #ffebe9; color: #a40e26; }
.close { flex: none; border: none; background: none; font: 18px/1 system-ui, sans-serif; color: #57606a; cursor: pointer; padding: 0 2px; }
.close:hover { color: #1f2328; }
.body { padding: 10px 12px 12px; }
.body p { margin: 0 0 8px; }
.summary { white-space: pre-wrap; }
.muted { color: #57606a; }
.error { color: #a40e26; font-weight: 600; }
.kv { display: flex; gap: 8px; margin: 6px 0; align-items: baseline; }
.k { flex: none; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: .03em; color: #57606a; min-width: 56px; }
.v { min-width: 0; overflow-wrap: anywhere; }
code.v { font: 12px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace; background: #f6f8fa; padding: 1px 5px; border-radius: 4px; }
.sources { margin-top: 10px; padding-top: 8px; border-top: 1px solid #eaeef2; }
.sources ul { margin: 4px 0 0; padding-left: 18px; }
.sources li { margin: 2px 0; overflow-wrap: anywhere; }
.sources a { color: #1a64b0; text-decoration: none; }
.sources a:hover { text-decoration: underline; }
.loading { display: flex; align-items: center; gap: 8px; color: #57606a; }
.spinner { width: 14px; height: 14px; border: 2px solid #d0d7de; border-top-color: #185fa5; border-radius: 50%; animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.retry { font: inherit; padding: 4px 12px; border-radius: 6px; border: 1px solid #d0d7de; background: #f6f8fa; cursor: pointer; }
@media (prefers-color-scheme: dark) {
  .popup { background: #161b22; color: #e6edf3; border-color: #30363d; }
  .head, .sources { border-color: #30363d; }
  .muted, .k, .close { color: #8d96a0; }
  code.v, .retry { background: #21262d; color: #e6edf3; border-color: #30363d; }
  .sources a { color: #6cb0f0; }
  .pill.llm { background: rgba(46,160,67,.18); color: #56d364; }
  .pill.extractive { background: rgba(56,139,253,.18); color: #79b8ff; }
  .pill.none { background: rgba(110,118,129,.2); color: #9ea7b3; }
  .pill.err { background: rgba(248,81,73,.18); color: #ff8e88; }
  .error { color: #ff8e88; }
}`;
  }
})();
