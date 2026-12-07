# FieldScout: Documentation-Grounded Contextual Help for Web Forms

CS410 course project. A Chrome extension shows a small help popup next to a web form field. The help comes from the website's **own documentation**: we crawl it, index it, and retrieve the right passage with BM25 plus semantic search. An LLM then writes a short explanation that cites **only** those passages. When nothing relevant is found, the popup says *No documentation found* instead of guessing.

```
 ┌──────────── Chrome extension (extension/) ────────────┐        ┌──────────── Backend (backend/) ─────────────┐
 │ content.js: detect field → extract context            │  POST  │ api.py   /help                              │
 │   label, placeholder, name/id, aria-describedby,      │ ─────▶ │ retrieve.py  query = label×2 + helper +     │
 │   fieldset legend / section heading, page title       │  /help │   name tokens + section + page title        │
 │ "?" badge → popup (Shadow DOM)                        │        │   BM25 ⊕ MiniLM (linear fusion)             │
 │   spinner (fast lookup: instant "not found")          │ ◀───── │   "not found" gate (score thresholds)       │
 │   then LLM summary + format + example + sources       │  JSON  │ explain.py  grounded prompt → Illinois Chat │
 └───────────────────────────────────────────────────────┘        │   (qwen3:32b), citation check, fallbacks    │
                                                                  └──────────────▲──────────────────────────────┘
                                         crawl.py → extract.py → chunk.py → index.py (data/<site>/chunks.jsonl, embeddings.npy)
```

Supported demo sites: **GitHub** (docs.github.com), **GitLab** (docs.gitlab.com), **PyPI** (pypi.org/help, docs.pypi.org), and **Zenodo** (help.zenodo.org). You can add a site by giving it an entry in [backend/app/sites.yaml](backend/app/sites.yaml).

## Setup

Requires Python 3.9+ and Google Chrome.

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -r backend/requirements.txt sentence-transformers
```

```bash
cp .env.example .env   # then set ILLINOIS_CHAT_API_KEY (and ILLINOIS_CHAT_COURSE)
```

`sentence-transformers` is optional. Without it, retrieval falls back to BM25 only.

## Build the indexes

```bash
cd backend
../.venv/bin/python cli.py rebuild github    # polite crawl (robots.txt, 0.5 s delay, allow-list) + chunk + BM25/embeddings
../.venv/bin/python cli.py query github "Repository name" --page-title "Create a New Repository" --explain
```

Repeat for `gitlab`, `pypi`, and `zenodo`, or use the admin page described below. Crawling all four takes about 5 minutes.
Without `DATABASE_URL`, everything is written to `data/` (gitignored): `sites.json` (seeded once from
`backend/app/sites.yaml`), `<site>/pages.json`, `chunks.jsonl`, and `embeddings.npy`.

## Run

```bash
.venv/bin/uvicorn app.api:app --app-dir backend --port 8000
```

- **Extension:** open `chrome://extensions`, turn on Developer mode, click **Load unpacked**, and choose `extension/`. Then focus a field on github.com/new, gitlab.com/projects/new, pypi.org, or zenodo.org/uploads/new and click **?** (or press Alt+/).
- **No-login demo:** open <http://localhost:8000/demo/>. It serves the saved form pages from `eval/fixtures/` with the content script injected, so you don't need to install the extension or sign in.

Without `DATABASE_URL` the server uses `data/`. With it, the server uses Postgres. The code is the same either way.

API: `POST /help` with `{hostname, page_url, field: {label, placeholder, name, id, type, describedby, section, page_title}, use_llm?, method?, debug?}`. It returns `{found, mode: llm|extractive|none, site, summary, format_hint, example, sources: [{title, heading, url}]}`. The other endpoints are `GET /health`, `GET /sites`, and the password-protected `/admin`. Over the rate limit, `/help` returns 429 with `Retry-After`.

## Admin page and keeping docs fresh

Set `ADMIN_PASSWORD` (and `SESSION_SECRET` so logins survive restarts), start the server, and open <http://localhost:8000/admin>.

- **Sites:** add, edit, enable/disable, or delete a site: name, form domains, seed URLs, allow prefixes, deny patterns, max pages,
  and optional gate thresholds. **Preview scope** fetches only the seed pages and lists which links would be followed or skipped,
  so you can tune allow/deny before crawling. **Export/Import** downloads or uploads all site configs as YAML.
- **Freshness badge:** green *fresh* (refreshed within 14 days), amber *aging* (14–45 days), red *stale* (over 45 days).
  Two extra badges: *config changed* (settings edited after the last refresh) and *N page changes pending* (found by the last check).
- **Check for changes** (read-only): makes a conditional GET for every stored page (ETag / If-Modified-Since, so unchanged
  pages cost a 304) and compares a hash of the extracted text with the stored one. It also scans for in-scope links that
  aren't indexed yet. It reports changed / new / removed URLs and doesn't touch the index.
- **Refresh** (incremental): crawls again with conditional requests. Unchanged pages keep their chunks and embeddings. Only
  changed and new pages are re-chunked and re-embedded. Pages that return 404/410, fall out of scope, or are no longer linked
  are dropped. The update is written in one step, then the site's `index_version` goes up, which invalidates cached answers.
  If nothing can be fetched, the job fails and the old index stays.
- **Full rebuild:** re-downloads and re-indexes everything. Use it after changing extraction or chunking code.
- **Test a field:** type a label and see the top passages, the gate decision, and (optionally) the LLM answer.

Refreshes run only when an admin clicks a button; nothing runs on a schedule. The same jobs are available from the CLI:
`cli.py check|refresh|rebuild <site>`.

## Shared cloud deployment (Hugging Face Space + Supabase, free tiers)

Every extension user talks to one backend, so each site is crawled and indexed once and LLM answers are cached for everyone.

```
extension (many users) ── HTTPS ──▶ HF Docker Space: FastAPI (stateless; /help rate-limited, /admin password)
                                       ▼
                                    Supabase Postgres: sites, pages, chunks + embeddings, refresh_jobs, help_cache
```

1. **Supabase:** create a project. Under *Connect*, copy the **Session pooler** URI (IPv4-compatible) with your DB password filled in.
2. **Create the tables and copy the existing indexes** from your laptop. This doesn't re-crawl, so chunk ids and eval labels stay valid:
   ```bash
   cd backend && export DATABASE_URL='postgresql://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres'
   ```
   ```bash
   ../.venv/bin/python cli.py init-db && ../.venv/bin/python cli.py migrate-to-db
   ```
3. **Hugging Face:** create a new Space with SDK **Docker** (blank template). Under *Settings → Variables and secrets*, add these
   secrets: `DATABASE_URL`, `ILLINOIS_CHAT_API_KEY`, `ILLINOIS_CHAT_COURSE`, `ADMIN_PASSWORD`, and `SESSION_SECRET`
   (any long random string, e.g. `python -c "import secrets;print(secrets.token_urlsafe(32))"`).
4. **Push the code** into the Space. It rebuilds automatically in about 5–10 minutes:
   ```bash
   git clone https://huggingface.co/spaces/<user>/<space> ../fieldscout-space
   ```
   ```bash
   deploy/push_space.sh ../fieldscout-space
   ```
5. Check `https://<user>-<space>.hf.space/health`, then `/admin` and `/demo/`.
6. **Extension:** set the Space URL in `extension/config.js` (`FIELDSCOUT_DEFAULT_BACKEND`), reload the extension, and share the
   `extension/` folder (or a zip of it). Users can still switch backends on the options page.

Settings (env vars): `RATE_LIMIT_LLM` (default 20 LLM answers per 10 min per IP), `RATE_LIMIT_FAST` (120 per minute),
`MAX_CONCURRENT_LLM` (4), `PROXY_HOPS` (1), `SECURE_COOKIES` (the Dockerfile sets 1). Cached answers don't count toward the limit.

**Free-tier caveats:** the Space sleeps after about 48 h without traffic. The next request takes about a minute while it
wakes, and the popup shows "server is waking up" and retries on its own. Supabase pauses a project after about a week
without activity; restore it from the Supabase dashboard. The current four sites take about 21 MB of the 500 MB database limit.

## How grounding is enforced
1. **Retrieval gate:** if the top BM25 score or label-term coverage is weak, *and* the dense similarity is low, the API returns `found=false` and the LLM is never called.
2. **Prompt:** the LLM gets only the numbered passages and must return JSON with `citations`. It is told to set `found=false` if the passages don't explain the field.
3. **Validation:** citations must point to passages that were actually sent. An answer with no valid citations is replaced by the extractive passages. Sources shown in the popup are only the cited passages.
4. **Fallbacks:** if the LLM is unavailable or fails, the popup shows extractive snippets with links (labelled *Doc excerpts*).

Notes on Illinois Chat:
- It runs its own retrieval over files uploaded to the course and can splice citations to them into answers. The system prompt tells the model to ignore them, and `explain.clean_text` strips them. Keeping the course empty avoids the problem completely.
- A cache miss takes about 15–30 s. The popup shows a spinner meanwhile, and says "No documentation found" right away when retrieval finds nothing. LLM answers are cached on disk in `data/help_cache.jsonl`.

## Evaluation (`eval/`)

| Step | Command |
|---|---|
| Extract field contexts from fixtures | `.venv/bin/python eval/extract_fields.py` → `eval/fields.jsonl` (87 fields) |
| Relevance labels (automatic, LLM) | `.venv/bin/python eval/label_tool.py label` (the eval model judges the pooled top candidates of BM25/dense/hybrid × with/without context; `--relabel` redoes all) |
| Retrieval quality + coverage | `.venv/bin/python eval/run_retrieval_eval.py --tune` → P@k, R@k, MRR, gate coverage/false-found rate |
| Explanation accuracy | `.venv/bin/python eval/run_judge_eval.py --second-judge llama4:16x17b` → LLM-as-judge faithfulness, claim support, relevance, and agreement between the two judges |
| Report | `.venv/bin/python eval/report.py` → `eval/results/REPORT.md` |

Every step is automatic; no manual labeling or review is needed.

**Separate models for answering and evaluating.** The popup's answers are written by `ILLINOIS_CHAT_MODEL`
(default `qwen3:32b`). Relevance labels and the judge use `EVAL_MODEL` (default `gpt-oss:120b`), a different model
family, so the system isn't grading its own output. `--second-judge` grades the same answers with a third model and
reports how often the judges agree (agreement rate and Cohen's kappa); this replaces a manual spot-check.
Override per run with `label_tool.py label --model M` or `run_judge_eval.py --judge-model M`. Only models enabled for the
course on the uiuc.chat dashboard work. Currently enabled: qwen3:32b, gpt-oss:120b, gpt-oss:20b, gemma3:27b,
and llama4:16x17b.

The uiuc.chat course (`ILLINOIS_CHAT_COURSE=field-scout`) has a project-wide system prompt meant for the popup. Every
call sends its own system message, so the labeler and the judge aren't held to that prompt. Without one, gpt-oss refuses
non-popup tasks.

**Fixtures:**
- `pypi/register.html` and `gitlab/sign_up.html` are real snapshots.
- The other fixtures are pages that need a login (new repo, tokens, profiles, Zenodo upload). They are *reconstructed* from each live form's field structure and marked that way in an HTML comment at the top. For extra realism, replace them with "Save Page As" snapshots taken while signed in.

## Tests

```bash
cd backend && ../.venv/bin/python -m pytest -q
```

Refresh tests use a fake doc site (`httpx.MockTransport`). To run the store tests against Postgres too, set
`TEST_DATABASE_URL` to a throwaway database.

## Layout
```
backend/app/        config, sites.yaml (seed), crawl, extract, chunk, text, index, retrieve, llm, explain, api
backend/app/store/  Store interface: FileStore (data/) and PgStore (Postgres/Supabase), schema.sql
backend/app/        refresh (check/refresh/rebuild jobs, freshness), admin (+ templates/admin, static), ratelimit
backend/cli.py      sites | check | refresh | rebuild | index | query | init-db | migrate-to-db
extension/          MV3 extension (config.js, content.js, background.js, options), mock_server.py, test/
eval/               fixtures/, field_context.py (Python port of content.js extraction rules), label/eval/report scripts
Dockerfile, deploy/ Hugging Face Space image, Space README, push_space.sh, brand/make_icons.py (logo + icons)
```
