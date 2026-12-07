import pytest

from app import config, index, refresh, retrieve
from .fakesite import FakeSite, page

BASE = "https://docs.example.com/guide/"
LONG = " ".join(["Some detailed explanation text about this setting."] * 3)


def make_site():
    return FakeSite({
        BASE: page("Guide", [("Overview", "Welcome to the guide. " + LONG)], links=["a", "b", "/other/x"]),
        BASE + "a": page("Repository names", [("Repository name", "Names may use letters, digits and hyphens. " + LONG)]),
        BASE + "b": page("Visibility", [("Visibility", "Public repositories are visible to everyone. " + LONG)]),
        "https://docs.example.com/other/x": page("Out of scope", [("X", "Should never be crawled. " + LONG)]),
    })


@pytest.fixture
def site(file_store):
    file_store.save_site("ex", {"name": "Example", "form_domains": ["example.com"], "seeds": [BASE],
                                "allow": [BASE], "deny": [], "max_pages": 50})
    config.invalidate_sites()
    return file_store


def run(kind, fake, **kw):
    job = refresh.start_job("ex", kind, background=False, client=fake.client(), delay=0, **kw)
    from app.store import get_store
    return get_store().get_job(job)


def test_rebuild_indexes_in_scope_pages_only(site, fake_embed):
    fake = make_site()
    j = run("rebuild", fake)
    assert j["status"] == "succeeded", j
    pages = site.get_pages("ex")
    assert set(pages) == {BASE, BASE + "a", BASE + "b"}
    chunks, emb = site.get_index_data("ex")
    assert emb is not None and emb.shape[0] == len(chunks)
    assert all(c["page_url"] in pages for c in chunks)
    assert not any("other/x" in u for u, _ in fake.requests)
    assert config.load_sites(fresh=True)["ex"]["index_version"] == 1
    res = retrieve.search(index.load("ex"), {"label": "Repository name"}, method="bm25", thresholds={"min_bm25": 0.1})
    assert res.hits[0].chunk["page_url"] == BASE + "a"


def test_incremental_refresh_reembeds_only_changed_pages(site, fake_embed):
    fake = make_site()
    run("rebuild", fake)
    embedded_after_build = fake_embed["texts"]
    chunks_before, _ = site.get_index_data("ex")
    kept_ids = {c["id"] for c in chunks_before if c["page_url"] == BASE + "b"}

    fake.pages[BASE + "a"] = page("Repository names", [("Repository name", "Names must be 100 characters or less. " + LONG)])
    j = run("refresh", fake)
    assert j["status"] == "succeeded", j
    assert (j["pages_changed"], j["pages_new"], j["pages_removed"]) == (1, 0, 0)
    assert j["pages_unchanged"] == 2
    # Only page a's chunks were re-embedded.
    a_chunks = [c for c in site.get_index_data("ex")[0] if c["page_url"] == BASE + "a"]
    assert fake_embed["texts"] - embedded_after_build == len(a_chunks)
    assert "100 characters" in " ".join(c["text"] for c in a_chunks)
    assert kept_ids <= {c["id"] for c in site.get_index_data("ex")[0]}
    # Unchanged pages were requested conditionally and answered 304.
    assert any(u == BASE + "b" and etag for u, etag in fake.requests)
    assert config.load_sites(fresh=True)["ex"]["index_version"] == 2


def test_refresh_with_no_changes_keeps_index_version(site, fake_embed):
    fake = make_site()
    run("rebuild", fake)
    n = fake_embed["texts"]
    j = run("refresh", fake)
    assert (j["pages_changed"], j["pages_new"], j["pages_removed"], j["pages_unchanged"]) == (0, 0, 0, 3)
    assert fake_embed["texts"] == n
    assert config.load_sites(fresh=True)["ex"]["index_version"] == 1


def test_refresh_drops_removed_pages_and_adds_new_ones(site, fake_embed):
    fake = make_site()
    run("rebuild", fake)
    del fake.pages[BASE + "b"]
    fake.pages[BASE] = page("Guide", [("Overview", "Welcome to the guide. " + LONG)], links=["a", "c"])
    fake.pages[BASE + "c"] = page("Tokens", [("Token name", "A unique name for the token. " + LONG)])
    j = run("refresh", fake)
    assert j["status"] == "succeeded"
    assert set(site.get_pages("ex")) == {BASE, BASE + "a", BASE + "c"}
    assert j["pages_new"] == 1 and j["pages_removed"] == 1
    assert not any(c["page_url"] == BASE + "b" for c in site.get_index_data("ex")[0])


def test_refresh_clears_cached_answers_for_site(site, fake_embed):
    fake = make_site()
    run("rebuild", fake)
    site.cache_put("k1", "ex", {"site": "ex", "summary": "old"})
    site.cache_put("k2", "other", {"site": "other", "summary": "keep"})
    fake.pages[BASE + "a"] = page("Repository names", [("Repository name", "Changed text here. " + LONG)])
    run("refresh", fake)
    assert site.cache_get("k1") is None and site.cache_get("k2") is not None


def test_failed_refresh_keeps_existing_index(site, fake_embed):
    import httpx
    from app.crawl import make_client
    run("rebuild", make_site())
    before = site.get_index_data("ex")[0]
    version = config.load_sites(fresh=True)["ex"]["index_version"]

    def network_down(request):
        raise httpx.ConnectError("network down")

    job = refresh.start_job("ex", "refresh", background=False,
                            client=make_client(httpx.MockTransport(network_down)), delay=0)
    j = site.get_job(job)
    assert j["status"] == "failed" and "keeping the existing index" in j["error"]
    assert site.get_index_data("ex")[0] == before
    assert config.load_sites(fresh=True)["ex"]["index_version"] == version


def test_check_reports_changes_without_touching_index(site, fake_embed):
    fake = make_site()
    run("rebuild", fake)
    before = site.get_index_data("ex")[0]
    fake.pages[BASE + "a"] = page("Repository names", [("Repository name", "Brand new rules. " + LONG)])
    fake.pages[BASE] = page("Guide", [("Overview", "Welcome to the guide. " + LONG)], links=["a", "b", "d"])
    fake.pages[BASE + "d"] = page("New page", [("New", "Fresh docs. " + LONG)])
    del fake.pages[BASE + "b"]
    j = run("check", fake)
    assert j["status"] == "succeeded"
    chk = config.load_sites(fresh=True)["ex"]["last_check"]
    assert chk["changed_urls"] == [BASE + "a"] or BASE + "a" in chk["changed_urls"]
    assert BASE + "d" in chk["new_urls"] and BASE + "b" in chk["removed_urls"]
    assert site.get_index_data("ex")[0] == before
    f = refresh.freshness(config.load_sites(fresh=True)["ex"])
    assert f["pending_changes"] >= 3 and f["level"] == "fresh"


def test_one_job_per_site(site, fake_embed):
    jid = site.create_job("ex", "refresh")
    site.update_job(jid, status="running")
    with pytest.raises(ValueError, match="already has"):
        refresh.start_job("ex", "check", background=False)
    assert site.fail_unfinished_jobs("restart") == 1
    assert site.get_job(jid)["status"] == "failed"


def test_freshness_levels():
    import time
    now = time.time()
    assert refresh.freshness({"last_refreshed_at": None})["level"] == "never"
    assert refresh.freshness({"last_refreshed_at": now - 86400})["level"] == "fresh"
    assert refresh.freshness({"last_refreshed_at": now - 20 * 86400})["level"] == "aging"
    assert refresh.freshness({"last_refreshed_at": now - 60 * 86400})["level"] == "stale"
    assert refresh.freshness({"last_refreshed_at": now - 100, "updated_at": now})["config_changed"]


def test_new_site_with_dead_seed_fails_and_check_is_not_misleading(site, fake_embed):
    fake = FakeSite({})  # every URL 404s
    j = run("refresh", fake)
    assert j["status"] == "failed" and "seed" in j["error"]
    j = run("check", fake)
    assert j["status"] == "succeeded" and j["pages_removed"] == 0  # never indexed, so nothing was "removed"


def test_seeded_sites_are_not_flagged_config_changed(tmp_path):
    from app.store.file_store import FileStore
    seed = tmp_path / "sites.yaml"
    seed.write_text("sites:\n  ex:\n    name: Ex\n    form_domains: [example.com]\n    seeds: ['%s']\n    allow: ['%s']\n" % (BASE, BASE))
    st = FileStore(tmp_path / "data", seed_yaml=seed)
    st.mark_site("ex", last_refreshed_at=1000.0)
    assert not refresh.freshness(st.get_site("ex"), now=2000.0)["config_changed"]
    st.save_site("ex", {"max_pages": 10})
    assert refresh.freshness(st.get_site("ex"))["config_changed"]


# ---------------------------------------------------------------- GitHub Actions job runner (Vercel)
import json as _json

import httpx


@pytest.fixture
def github_runner(monkeypatch):
    monkeypatch.setattr(config, "JOB_RUNNER", "github")
    monkeypatch.setattr(config, "GITHUB_REPO", "owner/field-scout")
    monkeypatch.setattr(config, "GH_DISPATCH_TOKEN", "test-token")
    sent = []

    def client(status=204):
        def handler(req):
            sent.append(req)
            return httpx.Response(status, text="" if status == 204 else "Not Found")
        return httpx.Client(transport=httpx.MockTransport(handler))
    return sent, client


def test_github_runner_dispatches_workflow_and_leaves_job_queued(site, fake_embed, github_runner):
    sent, client = github_runner
    jid = refresh.start_job("ex", "refresh", client=client())
    j = site.get_job(jid)
    assert j["status"] == "queued" and "GitHub Actions" in j["log"]
    req = sent[0]
    assert req.url.path == "/repos/owner/field-scout/actions/workflows/refresh.yml/dispatches"
    assert req.headers["authorization"] == "Bearer test-token"
    assert _json.loads(req.content) == {"ref": "main", "inputs": {"job_id": str(jid)}}


def test_github_dispatch_failure_marks_job_failed(site, fake_embed, github_runner):
    _, client = github_runner
    jid = refresh.start_job("ex", "check", client=client(404))
    j = site.get_job(jid)
    assert j["status"] == "failed" and "GitHub returned 404" in j["error"]


def test_github_runner_without_token_fails_clearly(site, fake_embed, github_runner, monkeypatch):
    monkeypatch.setattr(config, "GH_DISPATCH_TOKEN", "")
    jid = refresh.start_job("ex", "check")
    assert "GH_DISPATCH_TOKEN" in site.get_job(jid)["error"]


def test_run_queued_job_executes_once(site, fake_embed):
    jid = site.create_job("ex", "rebuild", "admin")
    j = refresh.run_queued_job(jid, client=make_site().client(), delay=0)
    assert j["status"] == "succeeded" and j["pages_new"] == 3
    with pytest.raises(ValueError, match="not queued"):
        refresh.run_queued_job(jid, client=make_site().client(), delay=0)


def test_stale_job_does_not_block_the_site(site, fake_embed, monkeypatch):
    old = site.create_job("ex", "refresh")
    site.update_job(old, status="running")
    monkeypatch.setattr(config, "JOB_STALE_MINUTES", 0)
    jid = refresh.start_job("ex", "check", background=False, client=make_site().client())
    assert site.get_job(old)["status"] == "failed" and "marked as failed" in site.get_job(old)["error"]
    assert site.get_job(jid)["status"] == "succeeded"
