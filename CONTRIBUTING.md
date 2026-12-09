# Contributing to FieldScout

This guide covers running FieldScout locally, configuring and deploying the server, running the tests and the
evaluation, and how the code is organized. For what FieldScout does and how to use it, see the [README](README.md).

## Contents

- [Local setup](#local-setup)
- [Configuration](#configuration)
- [Deployment](#deployment)
- [API](#api)
- [Tests](#tests)
- [CLI](#cli)
- [Running the evaluation](#running-the-evaluation)
- [Project layout](#project-layout)

## Local setup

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

   Repeat for any other site listed in `backend/app/sites.yaml`. Without `DATABASE_URL`, indexes are written to `data/`.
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

To use the admin interface locally, set `ADMIN_PASSWORD` and `SESSION_SECRET` in `.env`, restart the server, and open
<http://localhost:8000/admin>. The [admin guide](README.md#admin-guide) in the README describes the interface.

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

## Deployment

The hosted setup runs on the free tiers of Vercel, Supabase, and GitHub Actions. The
[Components](README.md#components) section of the README shows how they connect.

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

| Service | Limits |
|---|---|
| Vercel Hobby | 300 s per request, 4 active CPU-hours and 1M requests per month. A new instance downloads the model and loads indexes, which takes a few seconds; the popup retries while the server starts. |
| GitHub Actions | Unlimited for public repositories; 2,000 minutes per month for private ones. Scheduled workflows are turned off after 60 days without commits. Re-enable the keep-alive from the **Actions** tab if that happens. |
| Supabase | 500 MB database. Each indexed site uses a few megabytes. Projects pause after a week without activity, which the keep-alive workflow prevents. |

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

## Tests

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

## CLI

`backend/cli.py` provides these commands:

| Command | Description |
|---|---|
| `sites` | List configured sites. |
| `check <site>`, `refresh <site>`, `rebuild <site>` | Run a job, as in the admin interface. |
| `query <site> <label>` | Show search results for a field label. Add `--explain` to also get the LLM answer. |
| `run-job <id>` | Run a queued job (used by GitHub Actions). |
| `init-db`, `migrate-to-db`, `ping-db` | Create the Postgres tables, copy local file data into Postgres, or check the database connection. |

## Running the evaluation

The [Evaluation](README.md#evaluation) section of the README describes the method, and
[Results](README.md#results) summarizes the latest run.

| Step | Command | Output |
|---|---|---|
| Build forms | `.venv/bin/python eval/make_fixtures.py` | Rebuilt forms in `eval/fixtures/` |
| Extract fields | `.venv/bin/python eval/extract_fields.py` | `eval/fields.jsonl` |
| Label relevance | `.venv/bin/python eval/label_tool.py label` | `eval/labels.jsonl` |
| Retrieval metrics | `.venv/bin/python eval/run_retrieval_eval.py --tune` | P@k, R@k, MRR, threshold accuracy |
| Answer quality | `.venv/bin/python eval/run_judge_eval.py --second-judge llama4:16x17b` | Faithfulness, claim support, judge agreement |
| Report | `.venv/bin/python eval/report.py` | `eval/results/REPORT.md` |

`label_tool.py` collects the top results from every search method and asks the evaluation model whether each one is
relevant to the field. `--relabel` labels everything again. Use `--model` or `--judge-model` to change models for one
run. Only models enabled for the Illinois Chat project can be used.

Notes:

- The labeler and judge send their own instructions, so the project's default system prompt doesn't affect them.
- If files are ever uploaded to the Illinois Chat project, its citations can appear in answers. `explain.clean_text`
  removes them.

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
