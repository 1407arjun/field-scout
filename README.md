# FieldScout

FieldScout is a Chrome extension that explains web form fields using the website's own documentation. Focus a field,
click the **?** button, and a popup shows a short explanation, the expected format, an example, and links to the
documentation sections it was written from. If the documentation doesn't cover the field, the popup says so instead of
guessing.

FieldScout was built for CS 410 (Text Information Systems) at the University of Illinois Urbana-Champaign.

- **Retrieval:** hybrid BM25 and MiniLM search over crawled documentation, with a threshold that decides whether
  anything relevant was found.
- **Grounded answers:** an LLM (through the Illinois Chat API) writes the explanation from the retrieved passages only,
  and every answer must cite them.
- **Shared server:** one backend indexes each site once and caches answers for all users. It includes an admin
  interface for adding sites and refreshing their documentation.
- **Automatic evaluation:** retrieval metrics and LLM-as-a-judge faithfulness scores, with no manual labeling.

Supported sites: GitHub, GitLab, PyPI, and Zenodo. Sites can be added from the admin interface.

## Contents

- [How it works](#how-it-works)
- [Quickstart](#quickstart)
- [Configuration](#configuration)
- [Admin interface](#admin-interface)
- [Deployment](#deployment)
- [API](#api)
- [Evaluation](#evaluation)
- [Development](#development)
- [Project layout](#project-layout)

## How it works

```
 Chrome extension (extension/)                          Backend (backend/)
 ┌───────────────────────────────────────┐   POST    ┌──────────────────────────────────────────────┐
 │ content.js: detect the focused field, │  /help    │ retrieve.py: query from label, helper text,  │
 │ read its label, placeholder, name/id, │ ────────▶ │ name, section and page title; BM25 + MiniLM   │
 │ helper text, section and page title   │           │ fusion; "no documentation" threshold          │
 │ popup: summary, format, example,      │ ◀──────── │ explain.py: grounded prompt to Illinois Chat, │
 │ sources                               │   JSON    │ citation check, extractive fallback           │
 └───────────────────────────────────────┘           └──────────────────────▲───────────────────────┘
                                   crawl.py → extract.py → chunk.py → index.py (BM25 + embeddings)
```

1. **Indexing.** For each site, the crawler fetches documentation pages within a configured URL scope. It respects
   robots.txt and waits 0.5 s between requests. Pages are split into chunks by heading and indexed with BM25 and
   [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) embeddings.
2. **Retrieval.** The extension sends a description of the field, never its value. The server builds a query from it
   and ranks chunks with a weighted fusion of BM25 and cosine scores. If the best match is weak on both, the server
   returns "not found" without calling the LLM.
3. **Explanation.** The LLM receives only the numbered passages and must return JSON with citations. Answers that cite
   no valid passage are replaced with extractive excerpts. If the LLM is unavailable, the popup shows the top excerpts
   with links.

The popup runs a fast retrieval-only request alongside the LLM request, so "not found" appears immediately. An
uncached LLM answer takes about 10–30 s; cached answers return instantly.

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
| `ILLINOIS_CHAT_COURSE` | | Illinois Chat course name, e.g. `field-scout`. |
| `ILLINOIS_CHAT_MODEL` | `qwen3:32b` | Model that writes answers. |
| `EVAL_MODEL` | `gpt-oss:120b` | Model used for evaluation labels and judging. |
| `LLM_TIMEOUT_S` | `60` | Timeout for one LLM request, in seconds. |
| `MAX_CONCURRENT_LLM` | `4` | Concurrent LLM requests per server instance. |
| `DATABASE_URL` | | Postgres connection string. When unset, data is stored in files under `data/`. |
| `ADMIN_PASSWORD` | | Password for `/admin`. The admin interface is turned off when unset. |
| `SESSION_SECRET` | | Key that signs admin sessions. Use a long random string. |
| `SECURE_COOKIES` | `1` on Vercel, else `0` | Mark the admin session cookie `Secure`. |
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

Each site page has three jobs:

| Job | What it does |
|---|---|
| **Check for changes** | Sends a conditional request for every stored page and compares a hash of the extracted text. Reports changed, new, and removed pages without touching the index. |
| **Refresh** | Crawls again with conditional requests. Re-indexes only changed and new pages, and drops pages that return 404/410 or fall out of scope. Cached answers for the site are invalidated. If nothing can be fetched, the job fails and the existing index stays. |
| **Rebuild** | Downloads and re-indexes every page. Use after changing extraction or chunking code. |

Jobs only run when started from the admin interface or the CLI (`cli.py check|refresh|rebuild <site>`); nothing runs
on a schedule.

## Deployment

The hosted setup runs on free tiers of Vercel, Supabase, and GitHub Actions. All extension users share one server,
so each site is indexed once and answers are cached for everyone.

```
 extension ── HTTPS ──▶ Vercel: FastAPI as one Python function
                           │   admin jobs ──▶ GitHub Actions: cli.py run-job <id>
                           ▼                         │
                        Supabase Postgres  ◀─────────┘
                        (sites, pages, chunks, jobs, answer cache, rate limits)
```

A Vercel function can run for at most 300 seconds, and a crawl can take longer. On Vercel, admin jobs are therefore
recorded in Postgres and run by the `Refresh job` GitHub Actions workflow, which reports progress back to the
database. Semantic search runs on ONNX Runtime instead of PyTorch to stay under Vercel's 500 MB function size limit.
The vectors are identical to the PyTorch ones.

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

### Other hosts

The `Dockerfile` runs the same app on any container host; refresh jobs then run in a background thread. Hugging Face
Docker Spaces require a paid plan; `deploy/push_space.sh` pushes the app to a Space.

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/help` | Help for one form field. |
| `GET` | `/sites` | Enabled sites and whether each is indexed. |
| `GET` | `/health` | Returns `{"status": "ok"}`. |
| `GET` | `/privacy` | Privacy policy for the extension. |
| `GET` | `/demo/` | Saved forms with the content script loaded. |
| | `/admin/` | Admin interface (password protected). |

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
doesn't grade its own output. A second judge measures agreement between graders.

| Step | Command | Output |
|---|---|---|
| Extract fields | `.venv/bin/python eval/extract_fields.py` | `eval/fields.jsonl` |
| Label relevance | `.venv/bin/python eval/label_tool.py label` | `eval/labels.jsonl` |
| Retrieval metrics | `.venv/bin/python eval/run_retrieval_eval.py --tune` | P@k, R@k, MRR, threshold accuracy |
| Answer quality | `.venv/bin/python eval/run_judge_eval.py --second-judge llama4:16x17b` | Faithfulness, claim support, judge agreement |
| Report | `.venv/bin/python eval/report.py` | `eval/results/REPORT.md` |

`label_tool.py` has the evaluation model judge the pooled top candidates from every retrieval method; `--relabel`
labels everything again. Use `--model` or `--judge-model` to change models for one run. Only models enabled for the
course in Illinois Chat can be used.

Results with hybrid retrieval and page context (full numbers in `eval/results/REPORT.md`):

| Metric | Value |
|---|---|
| Precision@1 / MRR | 0.685 / 0.780 |
| Recall@3 | 0.663 |
| Coverage (answer shown and a relevant passage in the top 3) | 82.2% |
| Mean faithfulness (1–5) | 4.37 |
| Answers fully supported by cited passages | 65.3% |
| Claims supported by cited passages | 88.7% |
| Fields without documentation correctly reported as not found | 50.0% |

Notes:

- `pypi/register.html` and `gitlab/sign_up.html` are saved copies of the live pages. The other fixtures are forms that
  need a login; they are reconstructed from the live forms' fields and marked as such in a comment at the top.
- The Illinois Chat course has a project-wide system prompt for the popup. The labeler and judge send their own system
  messages so they aren't bound by it.
- Illinois Chat can add citations to files uploaded to the course. `explain.clean_text` removes them; keeping the
  course free of uploaded files avoids them entirely.

## Development

Run the tests:

```bash
cd backend && ../.venv/bin/python -m pytest -q
```

Refresh tests use a fake documentation site built on `httpx.MockTransport`. To also run the Postgres store tests,
set `TEST_DATABASE_URL` to a throwaway database.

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
| `query <site> <label>` | Show retrieval results for a field label; add `--explain` for the LLM answer. |
| `run-job <id>` | Run a queued job (used by GitHub Actions). |
| `init-db`, `migrate-to-db`, `ping-db` | Create the Postgres schema, copy file-store data into Postgres, check the connection. |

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
deploy/               Hugging Face Space files, extension packaging script, icon generator
```
