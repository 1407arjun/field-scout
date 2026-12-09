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
  let origin;
  try { origin = new URL(url).origin; } catch { setMsg($("status"), "Enter a full URL, for example https://field-scout-api.vercel.app.", "err"); return false; }
  // Only the hosted backend is granted at install; any other backend (e.g. localhost while developing)
  // is requested here, from the click, so Chrome can ask the user. Already-granted origins don't prompt.
  let granted = false;
  try { granted = await chrome.permissions.request({ origins: [origin + "/*"] }); } catch (_) { granted = false; }
  if (!granted) {
    setMsg($("status"), `Not saved. FieldScout needs permission to connect to ${origin}. Only https:// servers, localhost and 127.0.0.1 are supported.`, "err");
    return false;
  }
  const hosts = $("disabledHosts").value.split(/[\s,]+/).map((h) => h.trim().toLowerCase()).filter(Boolean);
  await chrome.storage.sync.set({ enabled: $("enabled").checked, backendUrl: url, disabledHosts: hosts });
  setMsg($("status"), "Saved", "ok");
  setTimeout(() => setMsg($("status"), ""), 2000);
  return true;
}

async function test() {
  if (!(await save())) return setMsg($("health"), "");
  setMsg($("health"), "Checking…");
  const res = await chrome.runtime.sendMessage({ type: "health" });
  if (res && res.ok && res.data && res.data.status === "ok") setMsg($("health"), "Connected", "ok");
  else if (res && res.code === "waking") setMsg($("health"), "The server is starting. Try again in a minute.", "err");
  else setMsg($("health"), `Couldn't connect: ${(res && res.error) || "unexpected response"}`, "err");
}

$("save").addEventListener("click", save);
$("test").addEventListener("click", test);
load();
