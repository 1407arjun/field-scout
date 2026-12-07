"""Contract tests run against every store implementation.
PgStore runs only when TEST_DATABASE_URL points at a disposable Postgres database (it is wiped)."""
import numpy as np
import pytest

from app.store import PageUpdate
from app.store.file_store import FileStore

from .conftest import pg_dsn


def _pg():
    from app.store.pg_store import PgStore
    s = PgStore(pg_dsn())
    s.init_schema()
    with s.pool.connection() as conn:
        conn.execute("TRUNCATE sites, pages, chunks, refresh_jobs, help_cache, rate_limits RESTART IDENTITY CASCADE")
    return s


@pytest.fixture(params=["file", "pg"])
def store(request, tmp_path):
    if request.param == "file":
        yield FileStore(tmp_path / "d")
    else:
        if not pg_dsn():
            pytest.skip("TEST_DATABASE_URL not set")
        s = _pg()
        yield s
        s.close()


def chunk(cid, url, text="hello world"):
    return {"id": cid, "url": url, "page_url": url, "anchor": "", "link": url, "title": "T", "heading_path": ["T"],
            "heading": "T", "text": text, "n_words": 2}


def test_site_crud_and_bookkeeping(store):
    store.save_site("s1", {"name": "One", "form_domains": ["a.com"], "seeds": ["https://a.com/d/"],
                           "allow": ["https://a.com/d/"], "thresholds": {"min_bm25": 3.0}})
    s = store.get_site("s1")
    assert s["name"] == "One" and s["form_domains"] == ["a.com"] and s["thresholds"] == {"min_bm25": 3.0}
    assert s["enabled"] is True and s["index_version"] == 0 and s["updated_at"]
    store.save_site("s1", {"name": "Uno"})
    assert store.get_site("s1")["name"] == "Uno" and store.get_site("s1")["seeds"] == ["https://a.com/d/"]
    store.mark_site("s1", index_version=3, last_check={"changed": 2})
    assert store.get_site("s1")["index_version"] == 3 and store.get_site("s1")["last_check"] == {"changed": 2}
    store.mark_site("s1", last_check=None)
    assert store.get_site("s1")["last_check"] is None
    assert list(store.list_sites()) == ["s1"]


def test_apply_refresh_replaces_per_page_and_keeps_vectors_aligned(store):
    store.save_site("s", {"name": "S"})
    u1, u2 = "https://x/1", "https://x/2"
    v = lambda n, k: np.full((n, 4), k, dtype=np.float32)
    store.apply_refresh("s", [PageUpdate({"url": u1, "content_hash": "h1"}, [chunk("a", u1), chunk("b", u1)], v(2, 1)),
                              PageUpdate({"url": u2, "content_hash": "h2"}, [chunk("c", u2)], v(1, 2))], [], replace_all=True)
    chunks, emb = store.get_index_data("s")
    assert sorted(c["id"] for c in chunks) == ["a", "b", "c"] and emb.shape == (3, 4)
    by_id = {c["id"]: emb[i] for i, c in enumerate(chunks)}
    assert by_id["c"][0] == 2 and by_id["a"][0] == 1

    # page 1 changes (one chunk), page 2 metadata-only update
    store.apply_refresh("s", [PageUpdate({"url": u1, "content_hash": "h1b"}, [chunk("a2", u1, "new")], v(1, 5)),
                              PageUpdate({"url": u2, "content_hash": "h2", "etag": "E"})], [])
    chunks, emb = store.get_index_data("s")
    by_id = {c["id"]: emb[i] for i, c in enumerate(chunks)}
    assert set(by_id) == {"a2", "c"} and by_id["a2"][0] == 5 and by_id["c"][0] == 2
    assert store.get_pages("s")[u2]["etag"] == "E" and store.get_pages("s")[u1]["content_hash"] == "h1b"

    store.apply_refresh("s", [], [u1])
    assert [c["id"] for c in store.get_index_data("s")[0]] == ["c"] and list(store.get_pages("s")) == [u2]
    assert store.stats("s") == {"pages": 1, "chunks": 1}


def test_jobs_and_cache(store):
    store.save_site("s", {"name": "S"})
    store.save_site("t", {"name": "T"})
    j = store.create_job("s", "refresh")
    store.update_job(j, status="running", pages_new=4)
    store.append_job_log(j, "line one")
    store.append_job_log(j, "line two")
    got = store.get_job(j)
    assert got["status"] == "running" and got["pages_new"] == 4 and got["log"] == "line one\nline two\n"
    assert store.running_job("s")["id"] == j and store.running_job("t") is None
    assert store.fail_unfinished_jobs("restart") == 1 and store.get_job(j)["status"] == "failed"

    store.cache_put("k1", "s", {"summary": "x"})
    store.cache_put("k2", "t", {"summary": "y"})
    assert store.cache_get("k1") == {"summary": "x"}
    store.cache_clear("s")
    assert store.cache_get("k1") is None and store.cache_get("k2") == {"summary": "y"}

    store.delete_site("t")
    assert store.get_site("t") is None and store.cache_get("k2") is None


def test_shared_rate_limit_counter(store):
    if not store.shared_rate_limits:
        pytest.skip("this store keeps rate limits in memory")
    assert [store.rate_hit("llm", "c1", 600) for _ in range(3)] == [1, 2, 3]
    assert store.rate_hit("llm", "c2", 600) == 1        # per client
    assert store.rate_hit("fast", "c1", 600) == 1       # per bucket
    assert store.rate_hit("llm", "c1", 1200) == 1       # new window starts from zero
