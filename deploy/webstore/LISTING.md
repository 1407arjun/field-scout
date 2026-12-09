# Chrome Web Store submission: FieldScout

Text to paste into the Developer Dashboard (`chrome.google.com/webstore/devconsole`). Build the upload first:

```bash
python3 deploy/package_extension.py      # -> dist/fieldscout-extension-<version>.zip
```

For an update, raise `version` in `extension/manifest.json`, rebuild, and upload the new zip on the item's **Package** tab.

## Package

Upload `dist/fieldscout-extension-<version>.zip`.

## Store listing

**Name** (from the manifest): FieldScout: Documentation-Grounded Form Help

**Summary** (from the manifest): Shows help for web form fields, grounded in the site's official documentation.

**Description**

> Not sure what a form field is asking for? FieldScout puts a small **?** next to the field you're filling in.
> Click it (or press Alt+/) and you get a short explanation written from that website's **official documentation**,
> with the expected format, an example, and links to the exact documentation sections it came from.
>
> • Answers are grounded in real documentation, not guesses. If the docs don't cover a field, FieldScout says so.
> • Works on GitHub, GitLab, PyPI and Zenodo, with more sites added on the server without updating the extension.
> • Private by design: nothing is sent while you browse, and what you type into fields is never read or sent.
> • Turn it off globally or for specific websites from the options page.
>
> FieldScout is a CS 410 (Text Information Systems) course project at the University of Illinois Urbana-Champaign.
> It uses hybrid BM25 and semantic search over each site's documentation, and the Illinois Chat API for summaries.

**Category:** Productivity → Tools (or Developer Tools)

**Language:** English

**Graphics**
- Store icon, 128×128: `extension/icons/icon128.png`
- Screenshots, 1280×800 or 640×400 (at least 1, up to 5). For example, the help shown on
  `github.com/settings/tokens/new` ("Expiration") and on `pypi.org/account/register/`.
- Small promo tile, 440×280 (optional, recommended)

## Privacy practices tab

**Single purpose**

> FieldScout explains the web form field the user selects, using that website's official documentation.

**Permission justifications**

| Permission | Justification |
|---|---|
| `storage` | Saves the user's settings: on/off, the backend URL, and websites where FieldScout is turned off. |
| Host permission `https://field-scout-api.vercel.app/*` | FieldScout's own server. When the user asks for help on a field, the extension sends that field's description there and receives the explanation. |
| Content script on all sites (`<all_urls>`) | The help badge must appear on form fields of the documented websites, and the list of supported websites is managed on the server (sites can be added without an extension update). The script only reads the focused field's label and attributes, and sends nothing until the user clicks the badge. It never reads field values. |
| Optional host permissions (`http://localhost/*`, `http://127.0.0.1/*`, `https://*/*`) | Not granted at install. Requested only if the user changes the backend URL on the options page (for example to a self-hosted or local development server), for that one origin. |

**Remote code:** No, I am not using remote code. All JavaScript is in the package. The server returns only JSON
data, which is shown as plain text.

**Data usage.** Tick **Website content** only. That covers the field's label, placeholder, name/id, type, helper text,
section heading, and the page title, plus the page's origin and path. None of the other categories apply: no personally
identifiable, health, financial, authentication, personal communications, location, web history or user activity data.

Certify all three:
- I do not sell or transfer user data to third parties, outside of the approved use cases
- I do not use or transfer user data for purposes that are unrelated to my item's single purpose
- I do not use or transfer user data to determine creditworthiness or for lending purposes

**Privacy policy URL:** `https://field-scout-api.vercel.app/privacy`

## Distribution

- **Visibility:** Unlisted (anyone with the link can install it; it doesn't appear in search) or Public.
- **Regions:** All regions.

## Before each submission

- [ ] Backend is up: `https://field-scout-api.vercel.app/health` and `/privacy` load.
- [ ] Reviewers will try it: `github.com/settings/tokens/new` and `pypi.org/account/register/` should show answers.
      (Optional: in the **Test instructions** field, tell reviewers to focus a field on one of those pages and click **?**.)
- [ ] Version bumped in `extension/manifest.json`; zip rebuilt.
