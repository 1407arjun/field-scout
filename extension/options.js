const DEFAULTS = { backendUrl: self.FIELDSCOUT_DEFAULT_BACKEND || "http://localhost:8000", enabled: true, disabledHosts: [] };
const $ = (id) => document.getElementById(id);

function setMsg(el, text, cls) { el.textContent = text; el.className = cls || ""; }

async function load() {
  const s = await chrome.storage.sync.get(DEFAULTS);
  $("enabled").checked = !!s.enabled;
  $("backendUrl").value = s.backendUrl;
  $("disabledHosts").value = (s.disabledHosts || []).join("\n");
}

async function save() {
  const url = $("backendUrl").value.trim().replace(/\/+$/, "") || DEFAULTS.backendUrl;
  try { new URL(url); } catch { return setMsg($("status"), "Invalid URL", "err"); }
  const hosts = $("disabledHosts").value.split(/[\s,]+/).map((h) => h.trim().toLowerCase()).filter(Boolean);
  await chrome.storage.sync.set({ enabled: $("enabled").checked, backendUrl: url, disabledHosts: hosts });
  setMsg($("status"), "Saved.", "ok");
  setTimeout(() => setMsg($("status"), ""), 1500);
}

async function test() {
  await save();
  setMsg($("health"), "Checking…");
  const res = await chrome.runtime.sendMessage({ type: "health" });
  if (res && res.ok && res.data && res.data.status === "ok") setMsg($("health"), "Backend is up ✓", "ok");
  else if (res && res.code === "waking") setMsg($("health"), "Server is waking up; try again in about a minute.", "err");
  else setMsg($("health"), "Unreachable: " + ((res && res.error) || "unexpected response"), "err");
}

$("save").addEventListener("click", save);
$("test").addEventListener("click", test);
load();
