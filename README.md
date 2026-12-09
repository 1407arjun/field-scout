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
  without manual labeling.

The list of supported websites is on the [FieldScout server's home page](https://field-scout-api.vercel.app/). More
sites can be added from the admin interface.

<p align="center"><img src="docs/images/how-it-works.svg" alt="Request flow: when you click the help button, the extension describes the field, the server searches the site's documentation, Illinois Chat writes a short answer from the matched sections, and the popup shows it with links. If nothing matches, the popup says the field isn't documented." width="100%"></p>

## Contents

- [Illinois Chat](#illinois-chat)
- [Architecture](#architecture)
- [Using the extension](#using-the-extension)
- [Admin guide](#admin-guide)
- [Evaluation](#evaluation)
- [Results](#results)
- [Future work](#future-work)
- [Contributing](#contributing)
- [AI usage disclosure](#ai-usage-disclosure)

## Illinois Chat

[Illinois Chat](https://chat.illinois.edu) is the University of Illinois platform for using large language models.
FieldScout uses it for one thing: sending a prompt to a model and getting text back. It doesn't use Illinois Chat's
own document search; FieldScout finds the documentation itself and passes it in.

### Project settings

The Illinois Chat project (Illinois Chat calls a project a "course") has the following settings:

| Setting | Value | Description |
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

### Components

<p align="center"><img src="docs/images/architecture.svg" alt="FieldScout components: the Chrome extension and the admin talk to the server on Vercel. Vercel asks Illinois Chat for answers and reads and saves data in Supabase. Admin refreshes run on GitHub Actions, which writes results to Supabase and keeps it awake." width="100%"></p>

All extension users share one server, so each site is indexed once and saved answers are reused for everyone. The
server runs on Vercel, which limits each request to 300 seconds. Crawls can take longer, so admin jobs are run by a
GitHub Actions workflow that reports its progress back to the database.

## Using the extension

### Installation

FieldScout isn't published on the Chrome Web Store, so it's installed from this repository:

1. Download or clone this repository.
2. Open `chrome://extensions` in Chrome and turn on **Developer mode**.
3. Click **Load unpacked** and select the `extension/` folder.

The extension connects to the hosted FieldScout server by default, so no other setup is needed.

### Getting help on a field

1. Open a form on a supported website and click into a field. A **?** button appears next to it.
2. Click **?**, or press <kbd>Alt</kbd>+<kbd>/</kbd>. A popup opens next to the field.
3. Read the explanation. Links at the bottom open the documentation sections the answer was based on.

The label at the top of the popup indicates the type of answer:

| Label | Description |
|---|---|
| **From the docs** | A summary written from the site's documentation, with the expected format and an example when the documentation gives one. |
| **Excerpts** | The most relevant passages from the documentation, shown when a summary couldn't be written. |
| **Not documented** | The site's documentation doesn't explain this field. |
| **Can't connect** | The server couldn't be reached. Click **Retry** to try again. |
| **Busy** | Too many requests were sent in a short time. Wait a moment and click **Retry**. |

The first answer for a field takes about 10–30 seconds. Answers are saved, so the same field opens instantly after
that. If the server hasn't been used for a while, the popup shows that the server is starting and retries on its own.

Press <kbd>Esc</kbd> or click outside the popup to close it.

### Options

Click the FieldScout icon in Chrome's toolbar to open the options page. It has the following settings:

| Setting | Description |
|---|---|
| **Show help on form fields** | Turns FieldScout on or off on all websites. |
| **Turned off on these sites** | Websites where FieldScout is turned off. |
| **Server URL** | The FieldScout server the extension connects to. **Test connection** checks that it can be reached. |

### Privacy

The extension sends a description of the field (its label, hint text, section heading, and the page title) and the
page address without its query string. It never reads or sends what you type. The full
[privacy policy](https://field-scout-api.vercel.app/privacy) explains what is stored and for how long.

## Admin guide

Admins decide which websites FieldScout supports and keep their documentation up to date. Everything is done from the
admin interface in a browser.

### Signing in

Open <https://field-scout-api.vercel.app/admin> and enter the admin password. The password is set by whoever deployed
the server (the `ADMIN_PASSWORD` setting). After five wrong attempts, sign-in is blocked for a few minutes.

### Adding a site

Click **Add site** on the **Sites** page and fill in the form:

| Setting | Description |
|---|---|
| **Key** | A short ID for the site, such as `github`. It can't be changed later. |
| **Name** | The name shown in the admin interface and on the server's home page. |
| **Form domains** | The domains where the site's forms are, such as `github.com`. The extension uses these to pick the site. |
| **Enabled** | Whether the extension gets answers for these domains. |
| **Seed URLs** | The documentation pages the crawler starts from. |
| **Allowed URL prefixes** | Only links that start with one of these prefixes are followed. Every seed URL must match one. |
| **Deny patterns** | Links that contain any of these patterns are skipped, for example release notes or other languages. |
| **Maximum pages** | The most pages a single crawl will fetch. |
| **Answer thresholds** | Advanced. How close a match must be before FieldScout answers instead of saying "Not documented". The defaults work for most sites. |

Before saving, click **Preview crawl scope**. It fetches only the seed pages and lists which of their links would be
followed or skipped, so the allowed prefixes and deny patterns can be adjusted before a full crawl. After saving, open
the site and click **Rebuild** to index its documentation.

### Keeping documentation up to date

The **Sites** page shows how recently each site was refreshed: **Fresh** (within 14 days), **Aging** (14–45 days), or
**Stale** (more than 45 days). It also shows **Settings changed** when a site's settings were edited after its last
refresh, and the number of changed pages found by the last check.

Each site's page has buttons for the following jobs:

| Job | Description |
|---|---|
| **Check for changes** | Asks the website whether each stored page has changed and compares the page text with the saved copy. Reports how many pages changed, are new, or were removed. The index isn't modified. |
| **Refresh** | Crawls the site again and re-indexes only new and changed pages. Pages that no longer exist or are now outside the crawl rules are removed. Saved answers for the site are cleared. If no page can be fetched, the job fails and the existing index is kept. |
| **Rebuild** | Downloads and re-indexes every page. Use this for a new site, or after large changes to its settings. |

Jobs only run when an admin starts them; nothing runs on a schedule. Progress and logs appear in the **Jobs** list on
the site's page.

### Deleting a site

At the bottom of the site's page, under **Danger zone**, type the site's key and click **Delete site**. This removes
the site, its index, and its saved answers.

## Evaluation

The evaluation uses 222 fields from 38 real forms on 8 websites (`eval/fixtures/`) and runs without manual
labeling.
Answers are written by one model (`qwen3:32b`) and graded by a model from a different family (`gpt-oss:120b`), so the
system doesn't grade its own output. A third model (`llama4:16x17b`) also grades the answers, which shows how
consistent the grading is.

The evaluation measures the following:

- **Search quality:** whether the right documentation section is ranked near the top for each field, and whether
  fields without documentation are correctly reported as "Not documented".
- **Answer quality:** whether each claim in an answer is supported by the passages it cites.

`pypi/register.html` and `gitlab/sign_up.html` are saved copies of the live pages. The other forms require signing in
or are built with JavaScript, so they were rebuilt from the labels, help text, and options on the live forms. A comment
at the top of each one says so.

Instructions for running the evaluation are in [CONTRIBUTING.md](CONTRIBUTING.md#running-the-evaluation).

## Results

These results come from 222 fields on 38 forms across 8 websites: GitHub, GitLab, PyPI, Zenodo, npm, Docker Hub,
Hugging Face, and Read the Docs. The documentation covers 196 of the fields and doesn't cover the other 26. Full
numbers are in [eval/results/REPORT.md](eval/results/REPORT.md).

<p align="center"><img src="docs/images/retrieval-results.svg" alt="Mean reciprocal rank by search method: keywords plus meaning (hybrid) 0.754, keywords only 0.754, rank fusion 0.675, meaning only 0.488." width="100%"></p>

### Retrieval

The table below shows each search method with the page title and section heading included in the query. Precision@1
is the share of fields whose top result is relevant. Recall@3 is the share of all relevant sections that appear in the
top three results. Mean reciprocal rank (MRR) is higher when the first relevant section is ranked closer to the top.

| Method | Precision@1 | Recall@3 | MRR |
|---|---|---|---|
| Keywords + meaning (hybrid) | 0.617 | **0.628** | **0.754** |
| Keywords only (BM25) | **0.628** | 0.619 | **0.754** |
| Rank fusion (RRF) | 0.541 | 0.522 | 0.675 |
| Meaning only (MiniLM) | 0.347 | 0.352 | 0.488 |

- Hybrid search and keyword search perform about the same and are tied on mean reciprocal rank. Keyword search
  ranks a relevant section first slightly more often, and hybrid search places slightly more relevant sections in the
  top three. Meaning-based search is much weaker on its own.
- Including the page title and section heading in the query matters more than the choice of method. For hybrid search,
  mean reciprocal rank rises from 0.642 to 0.754.
- For 85.2% of fields with documentation, FieldScout shows an answer and a relevant section is in its top three results.

The table below shows the results for each website, using hybrid search:

| Site | Precision@1 | Recall@3 | MRR | Fields with documentation |
|---|---|---|---|---|
| Docker Hub | 0.857 | 0.731 | 0.889 | 21 |
| GitLab | 0.767 | 0.753 | 0.832 | 30 |
| GitHub | 0.688 | 0.659 | 0.789 | 32 |
| PyPI | 0.643 | 0.620 | 0.774 | 14 |
| Read the Docs | 0.556 | 0.426 | 0.756 | 27 |
| Zenodo | 0.625 | 0.667 | 0.755 | 24 |
| Hugging Face | 0.462 | 0.600 | 0.659 | 26 |
| npm | 0.318 | 0.557 | 0.560 | 22 |

Results vary by website. Docker Hub scores highest, and most of its forms have a dedicated documentation page. On npm
and Hugging Face, the most relevant section is more often ranked second or third than first.

### Answer quality

`qwen3:32b` wrote 188 answers, and `gpt-oss:120b` graded 187 of them against the passages they cited (one grading
request failed).

| Metric | Value |
|---|---|
| Average faithfulness score (1–5) | 4.31 |
| Individual claims supported by the cited passages | 87.2% |
| Answers where every claim is supported | 62.6% |
| Answers relevant to the field | 100% |

Most claims are supported, but more than a third of answers contain at least one detail the cited passages don't
state. A second grader (`llama4:16x17b`) rated 62.2% of answers fully supported. The two graders agreed on 58.9% of
answers (Cohen's kappa 0.12), so automatic grading is useful for comparing versions, but individual grades are noisy.

### Undocumented fields

- FieldScout showed an answer for 182 of the 196 documented fields (92.9%).
- It said "Not documented" for 14 of the 26 undocumented fields (53.8%). For the other 12, it showed an answer based
  on loosely related documentation.

The search step alone flags only 5 of the 26 undocumented fields; the rest of the "Not documented" results come from
the language model reporting that the passages don't describe the field. All websites use the default thresholds,
which favor answering over staying silent. This is the weakest part of the system and the main target for
improvement.

### Limitations

- The relevance labels come from a model rather than from people.
- 36 of the 38 forms were rebuilt from the live pages because those pages require signing in or are built with
  JavaScript. Only the GitLab and PyPI sign-up forms are saved copies.
- Undocumented fields are a small group (26), so the "Not documented" results have a wide margin of error.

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

## Contributing

Instructions for running FieldScout locally, configuring and deploying the server, running the tests and the
evaluation, and an overview of the code are in [CONTRIBUTING.md](CONTRIBUTING.md).

## AI usage disclosure

AI tools were used assist in building parts of the application, tooling, evaluation and documentation such as the frontend user/admin interface, extension interface, diagrams on the documentation, running the LLM evals and researching methodologies.
