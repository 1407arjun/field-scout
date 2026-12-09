# FieldScout extension

The FieldScout Chrome extension (Manifest V3) adds a **?** button to the focused form field. Clicking it, or pressing
<kbd>Alt</kbd>+<kbd>/</kbd>, opens a popup with an explanation from the FieldScout server's `/help` endpoint. The
extension is written in plain JavaScript and needs no build step.

## Install

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and select this `extension/` folder.

The extension uses the hosted server by default. To use a local server, open FieldScout's options (click the toolbar
icon, or **Details → Extension options**), set the server URL to `http://localhost:8000`, click **Save**, and allow
the permission Chrome asks for.

If Chrome reports that it can't load a file or folder starting with `_`, delete `extension/__pycache__/`. Python creates
it when `mock_server.py` is imported.

## Files

| File | Description |
|---|---|
| `manifest.json` | Content script on all sites, `storage` permission, and host access to the hosted server only. `localhost`, `127.0.0.1`, and other `https://` servers are optional permissions, requested from the options page. |
| `config.js` | Default server URL (`FIELDSCOUT_DEFAULT_BACKEND`). Must match `host_permissions` in the manifest. |
| `content.js` | Detects fields, extracts their context, and renders the button and popup in a shadow root. |
| `background.js` | Service worker that sends `POST /help` and `GET /health`, so pages served over HTTPS can reach a local HTTP server. |
| `options.html`, `options.js` | On/off switch, sites where FieldScout is turned off, server URL, and a connection test. |
| `mock_server.py` | Fake server with canned `/help` responses and a test page. Uses only the standard library. |
| `test/` | Test form and a `chrome.*` shim so `content.js` runs without installing the extension. |

## Testing with the mock server

```bash
python3 extension/mock_server.py
```

Open <http://localhost:8000/test/>, focus a field, and click **?**. The mock chooses a response from the field's label:

| Field | Expected result |
|---|---|
| Repository name | **From the docs** label, with a format, an example, and three sources. The response also contains a `<b>` tag and a `javascript:` URL; both must appear as plain text. |
| Description (excerpt mode) | **Excerpts** label (`extractive` mode). |
| The field under "Nothing documented here" | **Not documented** label. |
| Any uncached field after stopping the server | **Can't connect** label with a Retry button. |

The mock server prints each `field` payload it receives, which is useful for checking context extraction. The test page
works without the extension installed by loading `content.js` through `test/chrome_shim.js`. To run the mock on another
port, pass it as an argument: `python3 extension/mock_server.py 8765`.

With the real server running, <http://localhost:8000/demo/> serves the evaluation forms with the content script loaded.

## Behavior

- **Eligible fields:** `input` (except `hidden`, `submit`, `button`, `reset`, `image`, and `file`), `select`, and
  `textarea`. Fields are skipped if they are honeypots (`aria-hidden`, or `tabindex=-1` on a text field), have
  `type=search`, or sit inside `header`, `nav`, `footer`, or `[role=search]`. These rules match `eval/field_context.py`.
- **Label:** taken from `<label for>` or a wrapping label, then `aria-label`, then `aria-labelledby`, then the nearest
  preceding text. A radio group uses its fieldset legend. The section is the fieldset legend or the nearest preceding
  `h1`–`h4`.
- **Requests:** nothing is sent until the popup opens. The page URL is sent without its query string or fragment, and
  field values are never read.
- **Loading:** a retrieval-only request (about 0.3 s) and an LLM request start together. If retrieval finds nothing,
  "Not documented" appears immediately; otherwise the popup waits for the LLM answer, which can take 10–30 s when it
  isn't cached. Excerpts are shown only if the LLM request fails.
- **Server starting:** if the server returns a non-JSON response or 502, 503, or 504, the popup retries every 8 s, up to
  15 times. A 429 response shows **Busy** with a Retry button.
- **Caching:** responses are cached in memory per hostname, path, and field. Errors aren't cached.
- **Closing:** the popup closes when you press Escape (focus returns to the field), click outside it, or focus
  another field.
- **Safety:** all response text is inserted with `textContent`. Source links must be `http` or `https`, open in a new
  tab with `rel="noopener noreferrer"`, and at most three are shown.

## Packaging

```bash
python3 deploy/package_extension.py
```

This builds `dist/fieldscout-extension-<version>.zip`, which contains only the files the extension needs to run. Unzip it and use **Load unpacked**
on the folder. The privacy policy is served by the server at `/privacy`.
