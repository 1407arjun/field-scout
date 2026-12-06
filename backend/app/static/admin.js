// Admin UI behaviour: crawl-scope preview, live job progress, field test queries.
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
      out.replaceChildren(el("p", "muted", "Fetching seed pages…"));
      btn.disabled = true;
      try {
        const data = await post("/admin/api/preview", fd);
        out.replaceChildren();
        for (const s of data.results) {
          const box = el("div", "seed");
          box.appendChild(el("div", null, `${s.seed} — ${s.status ? "HTTP " + s.status : (s.error || "failed")}`));
          if (!s.seed_in_scope) box.appendChild(el("div", "error", "This seed is outside the allowed prefixes."));
          if (s.followed_total != null) {
            const cols = el("div", "cols");
            for (const [label, list, total] of [["Would follow", s.followed, s.followed_total], ["Skipped", s.skipped, s.skipped_total]]) {
              const col = el("div");
              col.appendChild(el("b", null, `${label} (${total})`));
              const ul = el("ul");
              for (const u of list) ul.appendChild(el("li", null, u));
              if (total > list.length) ul.appendChild(el("li", "muted", `… ${total - list.length} more`));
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
          tr.querySelectorAll(".js-n").forEach((td) => { const v = j[td.dataset.k]; td.textContent = v == null ? "–" : v; });
          tr.querySelector(".js-log").textContent = j.log || "";
          tr.querySelector(".js-status").replaceChildren(el("span", "badge blue", `${j.kind}: ${j.status}`));
          if (["queued", "running"].includes(j.status)) stillRunning = true;
        } catch (_) { stillRunning = true; }
      }
      if (stillRunning) setTimeout(tick, 2000); else location.reload();
    };
    setTimeout(tick, 1500);
  }

  // ---- test a field
  document.querySelectorAll(".js-test").forEach((form) => {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const out = form.parentElement.querySelector(".test-result");
      out.replaceChildren(el("p", "muted", form.elements.use_llm.checked ? "Searching and asking the LLM (can take ~30 s)…" : "Searching…"));
      try {
        const d = await post(`/admin/api/sites/${encodeURIComponent(form.dataset.site)}/test`, new FormData(form));
        out.replaceChildren();
        out.appendChild(el("p", d.found ? "ok" : "warn", d.found ? "Gate: documentation found" : `Gate: not found — ${d.reason}`));
        out.appendChild(el("p", "meta", `query tokens: ${d.query.join(" ")}`));
        if (d.answer) {
          const a = el("div", "hit");
          a.appendChild(el("div", "h", `Answer (${d.answer.mode})`));
          a.appendChild(el("div", null, d.answer.summary || "(no documentation found)"));
          if (d.answer.format_hint) a.appendChild(el("div", "meta", `Format: ${d.answer.format_hint}`));
          if (d.answer.example) a.appendChild(el("div", "meta", `Example: ${d.answer.example}`));
          out.appendChild(a);
        }
        d.hits.forEach((h, i) => {
          const box = el("div", "hit");
          box.appendChild(el("div", "h", `${i + 1}. ${h.heading}`));
          box.appendChild(el("div", "meta", `score ${h.score} · bm25 ${h.bm25} · cosine ${h.cosine} · label coverage ${h.coverage}`));
          const a = el("a", null, h.link); a.href = h.link; a.target = "_blank"; a.rel = "noopener";
          box.appendChild(a);
          box.appendChild(el("div", null, h.text));
          out.appendChild(box);
        });
      } catch (err) { out.replaceChildren(el("p", "error", err.message)); }
    });
  });
})();
