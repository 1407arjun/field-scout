# FieldScout Chrome extension (Manifest V3)

Shows a **?** badge next to the form field you focus. Clicking it (or pressing **Alt+/**) opens a popup with help text
from the backend's `/help` endpoint. That text is grounded in the site's official documentation. Plain JS, no build step.

| File | Role |
|---|---|
| `config.js` | Default backend URL (`FIELDSCOUT_DEFAULT_BACKEND`), the hosted Vercel backend. It must match `host_permissions` in the manifest. |
| `manifest.json` | MV3 manifest: content script on `<all_urls>`, `storage`, host access to the hosted backend only. `localhost`, `127.0.0.1` and other `https://` origins are optional permissions, requested from the options page when the backend URL is changed. |
| `content.js` | Field detection (focusin delegation, so fields added later work too), context extraction, badge and popup in a Shadow DOM, per-field cache. Styles are inlined in the shadow root. |
| `background.js` | Service worker that sends `POST /help` and `GET /health` (so HTTPS pages can reach the HTTP localhost backend) |
| `options.html` / `options.js` | Backend URL (asks Chrome for permission to reach a non-default backend), global on/off, list of disabled hostnames, "Test connection" button |
| `mock_server.py` | Stdlib-only fake backend with canned `/help` responses, plus a test page at `/test/` |
| `test/` | Test form page and a `chrome.*` shim so `content.js` can run without installing the extension |

## Load in Chrome
1. Go to `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and select this `extension/` folder.
3. It uses the hosted backend by default. To use a local one, open the toolbar icon (or **Details → Extension options**), set
   `http://localhost:8000`, click **Save**, and allow the permission Chrome asks for.

If Chrome says it can't load a file or folder starting with `_`, delete `extension/__pycache__/` (Python creates it
if something imports `mock_server.py`).

## Publish to the Chrome Web Store
`python3 deploy/package_extension.py` builds `dist/fieldscout-extension-<version>.zip` from an allowlist of runtime files.
The listing text, permission justifications and privacy answers are in `deploy/webstore/LISTING.md`. The privacy policy
is served by the backend at `/privacy`.

## Test with the mock backend
```bash
python3 extension/mock_server.py
```
Open <http://localhost:8000/test/>. Focus a field and click **?**. The mock picks a response mode from the field's text:
* "Repository name": **Documentation-grounded** (mode `llm`), with format, example and 3 sources. The canned response also
  includes a `<b>` tag, which should show as literal text, and a `javascript:` URL, which should show as plain text, not a link.
* "Description (excerpt mode)": **Doc excerpts** (mode `extractive`).
* The field under "Nothing documented here": **No documentation found**.
* Stop the server and open help on a field that wasn't cached yet: you should see the **Backend unreachable** state and a Retry button.

The mock server prints each `field` payload it receives, so you can check what context was extracted.
The test page also runs without the extension installed: it loads `content.js` through `test/chrome_shim.js`.
If the extension is installed, the page uses the extension instead.
You can run the mock on another port with `python3 extension/mock_server.py 8765`. The shim then uses that same origin.
To use the real extension with it, allow `localhost` from the options page.

With the real backend, run it on port 8000 instead and try github.com/new, GitLab's new project page, PyPI, or Zenodo upload.

## Behaviour notes
* Fields that get a badge: `input` (except `hidden`, `submit`, `button`, `reset`, `image`, `file`), `select`, `textarea`.
* Label lookup order: `<label for>` / wrapping label, then `aria-label`, then `aria-labelledby`, then the nearest preceding text (stops at headings).
  `section` is the `<fieldset>` legend if there is one, else the nearest preceding h1–h4.
* Responses are cached in memory per `hostname + path + field key`. Errors are not cached.
* The popup closes on Escape (focus goes back to the field), on an outside click, or when focus moves to another field.
  It repositions on scroll and resize.
* All response text is inserted with `textContent`. Source links are allowed only for `http(s)` URLs and open in a new tab
  with `rel="noopener noreferrer"`. At most 3 sources are shown.
* Loading: the popup shows only a spinner until the LLM answer (`use_llm: true`) arrives. That can take 15–30 s on a cache miss. A hidden fast lookup (`use_llm: false`, about 0.3 s) runs at the same time. If it finds nothing, "No documentation found" shows right away. If it finds something, the spinner text changes to "Writing a summary…". Its excerpts are shown only if the LLM call fails.
* Field skip rules match `eval/field_context.py`: honeypots (`aria-hidden`, or `tabindex=-1` on text fields), `type=search`, and anything inside `header`, `nav`, `footer`, or `[role=search]`. A radio group uses its fieldset legend as its label.
* With the real backend running, <http://localhost:8000/demo/> serves the eval form fixtures with this content script injected.
* Shared backend states: if the server is starting up or briefly unavailable (non-JSON reply or 502/503/504), the popup shows "The FieldScout server is waking up
  (about a minute)…" and retries every 8 s, up to 15 times. A 429 (rate limit) shows a *Busy* message with a Retry button.
