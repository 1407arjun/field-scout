# FieldScout

FieldScout is a Chrome extension that explains web form fields using the website's own documentation. Focus a field,
click the **?** button, and a popup shows a short explanation, the expected format, an example, and links to the
documentation sections it was written from. If the documentation doesn't cover the field, the popup says so instead of
guessing.

- **Search:** each site's documentation is crawled ahead of time and searched by both keywords and meaning. If
  nothing is close enough to the field, FieldScout reports that the field isn't documented.
- **Source-based answers:** a language model, accessed through Illinois Chat, writes each explanation using only
  the documentation passages it is given, and must name the passages it used.
- **Shared server:** one server indexes each site once and saves answers for all users. An admin interface is used to
  add sites and refresh their documentation.
- **Automatic evaluation:** search quality and answer accuracy are measured by scripts and a second language model,
  so no one has to label results by hand.

FieldScout currently supports GitHub, GitLab, PyPI, and Zenodo. More sites can be added from the admin interface.

<p align="center"><img src="docs/images/how-it-works.svg" alt="Request flow: when you click the help button, the extension describes the field, the server searches the site's documentation, Illinois Chat writes a short answer from the matched sections, and the popup shows it with links. If nothing matches, the popup says the field isn't documented." width="100%"></p>

## Contents

- [Illinois Chat](#illinois-chat)
- [Architecture](#architecture)
- [Quickstart](#quickstart)
- [Configuration](#configuration)
- [Admin interface](#admin-interface)
- [Deployment](#deployment)
- [API](#api)
- [Evaluation](#evaluation)
- [Results](#results)
- [Future work](#future-work)
- [Development](#development)
- [Project layout](#project-layout)

## Illinois Chat

[Illinois Chat](https://chat.illinois.edu) is the University of Illinois platform for using large language models.
FieldScout uses it for one thing: sending a prompt to a model and getting text back. It doesn't use Illinois Chat's
own document search; FieldScout finds the documentation itself and passes it in.

### Project settings

The Illinois Chat project (Illinois Chat calls a project a "course") has the following settings:

| Setting | Value | Purpose |
|---|---|---|
| Project name | `field-scout` | Every request names the project. Set as `ILLINOIS_CHAT_COURSE`. |
| API key | Created in the project's settings | Lets the FieldScout server make requests. Stored only in `.env` and as a server secret. |
| Models | `qwen3:32b`, `gpt-oss:120b`, `llama4:16x17b` (also `gpt-oss:20b`, `gemma3:27b`) | `qwen3:32b` writes the answers in the popup. `gpt-oss:120b` and `llama4:16x17b` grade answers during evaluation. |
| System prompt | A short default prompt about explaining form fields | Each request sends its own instructions too, so FieldScout doesn't rely on it. |
| Uploaded documents | None | If documents were uploaded, Illinois Chat would add its own search results and citations to answers. Leaving it empty keeps answers based only on the passages FieldScout sends. |

### Usage

Illinois Chat is used in two places:

- **In the popup:** when a field matches the documentation, the server sends the field description and the matching
  passages, and the model writes a short answer that names the passages it used. Answers are saved, so each field is
  only sent once.
- **During evaluation:** a different model marks which passages are relevant to each test field and grades each
  answer against its sources. See [Evaluation](#evaluation).

When nothing in the documentation matches a field, Illinois Chat isn't called at all.

## Architecture

<p align="center"><img src="docs/images/indexing.svg" alt="Indexing: an admin adds a site, the crawler reads its documentation pages, pages are split into sections by heading, each section is indexed by keywords and by meaning, and the result is saved in the database. A refresh updates only pages that changed." width="100%"></p>

1. **Indexing.** For each site, the crawler fetches documentation pages within a configured URL scope. It respects
   robots.txt and waits 0.5 s between requests. Pages are split into chunks by heading and indexed with BM25 and
   [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) embeddings.
2. **Retrieval.** The extension sends a description of the field, never its value. The server turns that description
   into a search query and ranks chunks by combining their keyword (BM25) and meaning (embedding similarity) scores.
   If even the best match scores low on both, the server reports that the field isn't documented and doesn't call the
   LLM.
3. **Explanation.** The LLM receives only the numbered passages and must reply in JSON that lists the passages it used.
   If an answer doesn't cite any of the passages it was given, the server shows excerpts from the top passages instead.
   The same happens when the LLM is unavailable.

When the popup opens, it sends a quick search-only request at the same time as the full request, so "Not documented"
appears right away. A new LLM answer takes about 10–30 seconds; answers that were already saved return instantly.

## Quickstart

Requirements: Python 3.9 or later, Google Chrome, and an [Illinois Chat](https://chat.illinois.edu) API key.

1. Create a virtual environment and install the dependencies:

   ```bash
   python3 -m venv .venv
   ```

   ```bash
   .venv/bin/python -m pip install -r backend/requirements.txt
   ```

2. Create `.env` from the example and set `ILLINOIS_CHAT_API_KEY`:

   ```bash
   cp .env.example .env
   ```

3. Build an index. A site takes 1–2 minutes to crawl:

   ```bash
   cd backend && ../.venv/bin/python cli.py rebuild github
   ```

   Repeat for `gitlab`, `pypi`, and `zenodo` as needed. Without `DATABASE_URL`, indexes are written to `data/`.
   The first build downloads the MiniLM ONNX model (90 MB, pinned to a revision and checksum-verified) to
   `~/.cache/fieldscout-models`.

4. Start the server from the repository root:

   ```bash
   .venv/bin/python -m uvicorn app.api:app --app-dir backend --port 8000
   ```

5. Load the extension: open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked**, and select the
   `extension/` folder. The extension uses the hosted server by default. To use your local one, open FieldScout's
   options, set the server URL to `http://localhost:8000`, and allow the permission Chrome asks for.

6. Open a supported form, such as `github.com/new`, focus a field, and click **?** (or press <kbd>Alt</kbd>+<kbd>/</kbd>).

To try FieldScout without the extension or signing in to each site, open <http://localhost:8000/demo/>. It serves
saved copies of the evaluation forms with the content script loaded.

Query the index directly from the command line:

```bash
cd backend && ../.venv/bin/python cli.py query github "Repository name" --page-title "Create a new repository" --explain
```

## Configuration

Settings are read from environment variables and from `.env` in the repository root.

| Variable | Default | Description |
|---|---|---|
| `ILLINOIS_CHAT_API_KEY` | | API key for Illinois Chat. Required for LLM answers. |
| `ILLINOIS_CHAT_COURSE` | | Illinois Chat project name (Illinois Chat calls it a course). Required for LLM answers. |
| `ILLINOIS_CHAT_MODEL` | `qwen3:32b` | Model that writes answers. |
| `EVAL_MODEL` | `gpt-oss:120b` | Model used for evaluation labels and judging. |
| `LLM_TIMEOUT_S` | `60` | Timeout for one LLM request, in seconds. |
| `MAX_CONCURRENT_LLM` | `4` | Concurrent LLM requests per server instance. |
| `DATABASE_URL` | | Postgres connection string. When unset, data is stored in files under `data/`. |
| `ADMIN_PASSWORD` | | Password for `/admin`. The admin interface is turned off when unset. |
| `SESSION_SECRET` | | Key that signs admin sessions. Use a long random string. |
| `SECURE_COOKIES` | `1` on Vercel, else `0` | Send the admin session cookie over HTTPS only. |
| `RATE_LIMIT_LLM_N`, `RATE_LIMIT_LLM_WINDOW` | `20`, `600` | Uncached LLM answers allowed per client IP per window (seconds). |
| `RATE_LIMIT_FAST_N`, `RATE_LIMIT_FAST_WINDOW` | `120`, `60` | Retrieval-only requests allowed per client IP per window. |
| `PROXY_HOPS` | `1` | Trusted proxies in front of the server, used to read the client IP from `X-Forwarded-For`. |
| `JOB_RUNNER` | `github` on Vercel, else `thread` | Where refresh jobs run: a background thread, or a GitHub Actions workflow. |
| `GITHUB_REPO`, `GH_DISPATCH_TOKEN` | | Repository (`owner/name`) and token used to start refresh workflows when `JOB_RUNNER=github`. |
| `JOB_STALE_MINUTES` | `120` | A job with no result after this long is marked failed. |
| `EMBED_BACKEND` | `onnx` | `onnx`, or `sentence-transformers` to use the PyTorch pipeline. |
| `EMBED_CACHE_DIR` | `~/.cache/fieldscout-models` | Where the ONNX model is stored (`/tmp` on Vercel). |
| `FORMHELP_DATA_DIR` | `data/` | Data directory for the file store. |

Cached answers don't count toward the rate limits. With Postgres, the limits are shared by all server instances. The
`rate_limits` table stores a salted hash of each client IP, not the address.

## Admin interface

Set `ADMIN_PASSWORD` and `SESSION_SECRET`, start the server, and open <http://localhost:8000/admin>.

For each site you can set its form domains, seed URLs, allowed URL prefixes, deny patterns, page limit, and answer
thresholds. **Preview crawl scope** fetches only the seed pages and lists the links that would be followed or skipped.
The site list marks each site as **Fresh** (refreshed in the last 14 days), **Aging** (14–45 days), or **Stale**
(over 45 days).

Each site's page has three buttons, and each one starts a job:

| Job | What it does |
|---|---|
| **Check for changes** | Asks the website whether each stored page has changed (using conditional requests), and compares the page text with the saved copy. Reports how many pages changed, are new, or were removed. The index isn't modified. |
| **Refresh** | Crawls the site again and re-indexes only new and changed pages. Pages that no longer exist (404 or 410) or are now outside the crawl rules are removed. Saved answers for the site are cleared. If no page can be fetched, the job fails and the existing index is kept. |
| **Rebuild** | Downloads and re-indexes every page. Use this after changing the code that extracts or splits page text. |

Jobs only run when started from the admin interface or the CLI (`cli.py check|refresh|rebuild <site>`); nothing runs
on a schedule.

## Deployment

The hosted setup runs on free tiers of Vercel, Supabase, and GitHub Actions. All extension users share one server,
so each site is indexed once and answers are cached for everyone.

<p align="center"><img src="docs/images/architecture.svg" alt="FieldScout components: the Chrome extension and the admin talk to the server on Vercel. Vercel asks Illinois Chat for answers and reads and saves data in Supabase. Admin refreshes run on GitHub Actions, which writes results to Supabase and keeps it awake." width="100%"></p>

A Vercel function can run for at most 300 seconds, and a crawl can take longer. On Vercel, admin jobs are therefore
recorded in Postgres and run by the `Refresh job` GitHub Actions workflow, which reports progress back to the
database. The meaning-based search runs on ONNX Runtime instead of PyTorch to stay under Vercel's 500 MB function
size limit. Both produce the same vectors.

### Supabase

1. Create a project. Under **Connect**, copy the **Transaction pooler** connection string (port 6543) and fill in the
   database password. This is `DATABASE_URL` in the steps below.
2. Create the tables and copy your local indexes into the database. This doesn't re-crawl, so chunk IDs and evaluation
   labels stay valid:

   ```bash
   cd backend && export DATABASE_URL='postgresql://postgres.<ref>:<password>@<region>.pooler.supabase.com:6543/postgres'
   ```

   ```bash
   ../.venv/bin/python cli.py init-db && ../.venv/bin/python cli.py migrate-to-db
   ```

   `init-db` is safe to run again after schema changes.

### GitHub

1. In the repository settings, under **Secrets and variables → Actions**, add the secret `DATABASE_URL`.
2. Create a fine-grained personal access token for this repository only, with **Actions: Read and write**
   permission. This is `GH_DISPATCH_TOKEN`; it is only used to start the refresh workflow.
3. The `Keep Supabase active` workflow runs a one-line query twice a week, so the free database isn't paused for
   inactivity. Run it once from the **Actions** tab to confirm the secret works.

### Vercel

1. Import the repository. Keep **Root Directory** as `./` and set **Framework Preset** to **Other**, so
   `vercel.json` defines the function.
2. Add these environment variables, then redeploy: `DATABASE_URL`, `ILLINOIS_CHAT_API_KEY`, `ILLINOIS_CHAT_COURSE`,
   `ADMIN_PASSWORD`, `SESSION_SECRET`, `GITHUB_REPO`, and `GH_DISPATCH_TOKEN`. Generate the session secret with:

   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

3. Open `/health`, then `/admin`, and run **Check for changes** on a site to confirm that jobs reach GitHub Actions.
4. Set the deployment URL as `FIELDSCOUT_DEFAULT_BACKEND` in `extension/config.js` and in `host_permissions` in
   `extension/manifest.json`.

### Free tier limits

| Service | Limits that matter here |
|---|---|
| Vercel Hobby | 300 s per request, 4 active CPU-hours and 1M requests per month. A new instance downloads the model and loads indexes, which takes a few seconds; the popup retries while the server starts. |
| GitHub Actions | Unlimited for public repositories; 2,000 minutes per month for private ones. Scheduled workflows are turned off after 60 days without commits. Re-enable the keep-alive from the **Actions** tab if that happens. |
| Supabase | 500 MB database (the four sites use about 21 MB). Projects pause after a week without activity, which the keep-alive workflow prevents. |

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/help` | Returns help for one form field. |
| `GET` | `/sites` | Lists enabled sites and whether each one is indexed. |
| `GET` | `/health` | Returns `{"status": "ok"}`. |
| `GET` | `/privacy` | Shows the extension's privacy policy. |
| `GET` | `/demo/` | Shows saved forms with the extension's content script loaded. |
| | `/admin/` | Opens the admin interface (password protected). |

`POST /help` request:

```json
{
  "hostname": "github.com",
  "page_url": "https://github.com/settings/tokens/new",
  "field": {"label": "Expiration", "placeholder": "", "name": "expiration", "id": "", "type": "select",
            "describedby": "", "section": "", "page_title": "New fine-grained personal access token"},
  "use_llm": true
}
```

Response:

```json
{
  "found": true,
  "mode": "llm",
  "site": "github",
  "summary": "Enter a date when the token should expire. ...",
  "format_hint": "Selectable duration",
  "example": "45 days",
  "sources": [{"title": "Managing your personal access tokens", "heading": "Creating a fine-grained personal access token", "url": "https://docs.github.com/..."}]
}
```

`mode` is `llm`, `extractive` (excerpts only), or `none`. The extension sends `page_url` without its query string or
fragment. Requests over the rate limit return `429` with a `Retry-After` header.

## Evaluation

The evaluation uses 87 fields from saved copies of 10 real forms (`eval/fixtures/`) and runs without manual labeling.
Answers are written by `ILLINOIS_CHAT_MODEL` and graded by `EVAL_MODEL`, a different model family, so the system
doesn't grade its own output. A second model also grades the answers, which shows how consistent the grading is.

| Step | Command | Output |
|---|---|---|
| Extract fields | `.venv/bin/python eval/extract_fields.py` | `eval/fields.jsonl` |
| Label relevance | `.venv/bin/python eval/label_tool.py label` | `eval/labels.jsonl` |
| Retrieval metrics | `.venv/bin/python eval/run_retrieval_eval.py --tune` | P@k, R@k, MRR, threshold accuracy |
| Answer quality | `.venv/bin/python eval/run_judge_eval.py --second-judge llama4:16x17b` | Faithfulness, claim support, judge agreement |
| Report | `.venv/bin/python eval/report.py` | `eval/results/REPORT.md` |

`label_tool.py` collects the top results from every search method and asks the evaluation model whether each one is
relevant to the field. `--relabel` labels everything again. Use `--model` or `--judge-model` to change models for one run. Only models enabled for the
Illinois Chat project can be used.

Notes:

- `pypi/register.html` and `gitlab/sign_up.html` are saved copies of the live pages. The other forms require signing
  in, so they were rebuilt from the fields on the live forms. A comment at the top of each one says so.
- The labeler and judge send their own instructions, so the project's default system prompt doesn't affect them.
- If files are ever uploaded to the Illinois Chat project, its citations can appear in answers. `explain.clean_text`
  removes them.

## Results

These results come from 87 fields on 10 forms across GitHub, GitLab, PyPI, and Zenodo. The documentation covers 73
of the fields and doesn't cover the other 14. Full numbers are in [eval/results/REPORT.md](eval/results/REPORT.md).

<p align="center"><img src="docs/images/retrieval-results.svg" alt="Mean reciprocal rank by search method: keywords plus meaning (hybrid) 0.780, keywords only 0.763, rank fusion 0.660, meaning only 0.519." width="100%"></p>

### Retrieval

- Combining keyword and meaning search gives the best ranking. Its top result is relevant for 68.5% of fields
  (precision@1), and its mean reciprocal rank is 0.780.
- Keyword search does most of the work and scores 0.763 on its own. Meaning-based search scores only 0.519 on its own,
  but it still improves the combined result.
- Including the page title and section heading in the search helps the keyword-based methods. For hybrid search,
  mean reciprocal rank rises from 0.704 to 0.780.
- For 82.2% of fields with documentation, FieldScout shows an answer and a relevant section is in its top three results.

| Site | Precision@1 | Recall@3 | MRR | Fields |
|---|---|---|---|---|
| GitHub | 0.667 | 0.635 | 0.761 | 24 |
| GitLab | 0.778 | 0.728 | 0.817 | 18 |
| PyPI | 0.583 | 0.585 | 0.736 | 12 |
| Zenodo | 0.684 | 0.685 | 0.795 | 19 |

### Answer quality

`qwen3:32b` wrote 75 answers, and `gpt-oss:120b` graded each one against the passages it cited.

| Measure | Result |
|---|---|
| Average faithfulness score (1–5) | 4.37 |
| Individual claims supported by the cited passages | 88.7% |
| Answers where every claim is supported | 65.3% |
| Answers relevant to the field | 100% |

Most answers are accurate, but about a third contain at least one detail the cited passages don't state. A second
grader (`llama4:16x17b`) was stricter: it rated 54.7% of answers fully supported, and the two graders agreed 62.7%
of the time (Cohen's kappa 0.23). Automatic grading is useful for comparing versions, but individual grades are noisy.

### Undocumented fields

- FieldScout showed an answer for 68 of the 73 documented fields (93.2%).
- It said "Not documented" for 7 of the 14 undocumented fields (50%). For the other 7, it showed an answer based on
  loosely related documentation.

The thresholds currently favor answering over staying silent. This is the weakest part of the system and the main
target for improvement.

### Limitations

The test set is small (87 fields on 4 sites), the relevance labels come from a model rather than
from people, and 8 of the 10 forms were rebuilt from the live pages because those pages require signing in.

## Future work

- **Automatic documentation discovery.** Adding a site currently means an admin enters the documentation URLs and crawl
  rules. FieldScout could instead start from the form's domain and find the documentation itself: check the page's
  own help links, `docs.` and `help.` subdomains, and `sitemap.xml`, then propose seed URLs and allowed prefixes for
  the admin to approve. Pages could also be indexed on demand, the first time someone asks about an unfamiliar site.
- **Undocumented field detection.** Tune the thresholds on more fields without documentation, or add a final
  check that asks the model whether the passages really describe the field.
- **Scheduled refreshes.** Run *Check for changes* on a schedule and refresh sites whose documentation changed,
  instead of waiting for an admin.
- **User feedback.** A "Was this helpful?" button would show how well answers work for real users, alongside
  the automatic evaluation.
- **Response time.** Stream the answer into the popup as it's written, and pre-generate answers for the most common
  fields on each site.
- **Browser support.** Package the extension for Firefox and Safari.

## Development

Run the tests:

```bash
cd backend && ../.venv/bin/python -m pytest -q
```

The refresh tests use a fake documentation site built with `httpx.MockTransport`. To also run the Postgres tests, set
`TEST_DATABASE_URL` to a database that can be wiped.

The extension can be tested without the real backend:

```bash
python3 extension/mock_server.py
```

See [extension/README.md](extension/README.md) for details.

To build a zip of the extension containing only its runtime files:

```bash
python3 deploy/package_extension.py
```

### CLI

`backend/cli.py` provides these commands:

| Command | Description |
|---|---|
| `sites` | List configured sites. |
| `check <site>`, `refresh <site>`, `rebuild <site>` | Run a job, as in the admin interface. |
| `query <site> <label>` | Show search results for a field label. Add `--explain` to also get the LLM answer. |
| `run-job <id>` | Run a queued job (used by GitHub Actions). |
| `init-db`, `migrate-to-db`, `ping-db` | Create the Postgres tables, copy local file data into Postgres, or check the database connection. |

## Project layout

```
backend/app/          FastAPI app: crawl, extract, chunk, index, retrieve, explain, llm, refresh, admin, ratelimit
backend/app/store/    Storage interface with file (data/) and Postgres implementations, schema.sql
backend/app/templates/ Admin and public pages
backend/cli.py        Command-line interface
backend/tests/        Test suite
extension/            Chrome extension (Manifest V3), mock server, test page
eval/                 Fixtures, field extraction, labeling, evaluation, report
api/, vercel.json     Vercel entry point and function settings
.github/workflows/    Refresh job and Supabase keep-alive workflows
deploy/               Extension packaging script, icon generator
docs/                 README diagrams and the script that generates them
```
