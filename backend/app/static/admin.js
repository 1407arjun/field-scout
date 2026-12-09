// Admin UI behaviour: crawl scope preview and live job progress.
// All server data is inserted with textContent (never innerHTML).
(() => {
  "use strict";
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = String(text); return n; };
  async function post(url, form) {
    const r = await fetch(url, { method: "POST", body: form, credentials: "same-origin" });
    let data = null;
    try { data = await r.json(); } catch (_) { /* non-JSON error page */ }
    if (!r.ok) throw new Error((data && (data.error || data.detail)) || `HTTP ${r.status}`);
    return data;
  }

  // ---- crawl scope preview
  document.querySelectorAll(".js-preview").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const form = btn.closest("form");
      const out = form.querySelector(".preview");
      const fd = new FormData();
      for (const k of ["seeds", "allow", "deny"]) fd.append(k, form.elements[k].value);
      out.replaceChildren(el("p", "muted small", "Fetching seed pages…"));
      btn.disabled = true;
      try {
        const data = await post("/admin/api/preview", fd);
        out.replaceChildren();
        for (const s of data.results) {
          const box = el("div", "seed");
          const head = el("div", "seed-url", s.seed);
          head.appendChild(el("span", "muted", s.status ? `HTTP ${s.status}` : (s.error || "Request failed")));
          box.appendChild(head);
          if (!s.seed_in_scope) box.appendChild(el("div", "error", "This seed URL is outside the allowed prefixes."));
          if (s.followed_total != null) {
            const cols = el("div", "cols");
            for (const [label, list, total] of [["Followed", s.followed, s.followed_total], ["Skipped", s.skipped, s.skipped_total]]) {
              const col = el("div");
              col.appendChild(el("b", null, `${label} (${total})`));
              const ul = el("ul");
              for (const u of list) ul.appendChild(el("li", null, u));
              if (total > list.length) ul.appendChild(el("li", "muted", `and ${total - list.length} more`));
              col.appendChild(ul);
              cols.appendChild(col);
            }
            box.appendChild(cols);
          }
          out.appendChild(box);
        }
      } catch (e) {
        out.replaceChildren(el("p", "error", e.message));
      } finally { btn.disabled = false; }
    });
  });

  // ---- live job progress
  const active = [...document.querySelectorAll("tr[data-job]")].filter((tr) => ["queued", "running"].includes(tr.dataset.status));
  if (active.length) {
    const tick = async () => {
      let stillRunning = false;
      for (const tr of active) {
        try {
          const r = await fetch(`/admin/api/jobs/${tr.dataset.job}`, { credentials: "same-origin" });
          if (!r.ok) continue;
          const j = await r.json();
          tr.querySelectorAll(".js-n").forEach((td) => { const v = j[td.dataset.k]; td.textContent = v == null ? "—" : v; });
          tr.querySelector(".js-log").textContent = j.log || "No output yet.";
          const kinds = { check: "Check", refresh: "Refresh", rebuild: "Rebuild" };
          const colors = { succeeded: "green", failed: "red", running: "blue", queued: "grey" };
          tr.querySelector(".js-status").replaceChildren(el("span", `badge ${colors[j.status] || "grey"}`, `${kinds[j.kind] || j.kind} · ${j.status}`));
          if (["queued", "running"].includes(j.status)) stillRunning = true;
        } catch (_) { stillRunning = true; }
      }
      if (stillRunning) setTimeout(tick, 2000); else location.reload();
    };
    setTimeout(tick, 1500);
  }
})();
