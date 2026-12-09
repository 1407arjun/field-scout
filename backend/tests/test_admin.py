import pytest
from fastapi.testclient import TestClient

from app import config, ratelimit

ORIGIN = {"origin": "http://testserver"}


@pytest.fixture
def client(file_store, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "s3cret")
    ratelimit.reset()
    from app.api import app
    with TestClient(app) as c:
        yield c
    ratelimit.reset()


def login(c):
    r = c.post("/admin/login", data={"password": "s3cret"}, headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303, r.text
    return r


SITE = {"key": "ex", "name": "Example", "form_domains": "example.com", "seeds": "https://docs.example.com/g/",
        "allow": "https://docs.example.com/g/", "deny": "?", "max_pages": "50", "enabled": "on"}


def test_admin_requires_login(client):
    assert client.get("/admin/", follow_redirects=False).headers["location"] == "/admin/login"
    assert client.get("/admin/api/jobs/1").status_code == 401
    r = client.post("/admin/sites", data=SITE, headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/login"


def test_wrong_password_and_login_rate_limit(client):
    for _ in range(5):
        assert "Wrong password" in client.post("/admin/login", data={"password": "nope"}, headers=ORIGIN).text
    assert "Too many attempts" in client.post("/admin/login", data={"password": "s3cret"}, headers=ORIGIN).text


def test_disabled_without_password(client, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "")
    assert "admin interface is turned off" in client.get("/admin/login").text
    assert client.get("/admin/", follow_redirects=False).status_code == 303


def test_create_edit_and_delete_site(client, file_store):
    login(client)
    r = client.post("/admin/sites", data=SITE, headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/admin/sites/ex")
    assert file_store.get_site("ex")["deny"] == ["?"]
    page = client.get("/admin/sites/ex").text
    assert "Example" in page and "Check for changes" in page and "Not indexed" in page

    r = client.post("/admin/sites/ex", data={**SITE, "name": "Renamed", "max_pages": "10"}, headers=ORIGIN,
                    follow_redirects=False)
    assert r.status_code == 303 and file_store.get_site("ex")["name"] == "Renamed"
    assert file_store.get_site("ex")["max_pages"] == 10
    assert "Renamed" in client.get("/admin/").text

    assert client.post("/admin/sites/ex/delete", data={"confirm": "wrong"}, headers=ORIGIN).status_code == 400
    r = client.post("/admin/sites/ex/delete", data={"confirm": "ex"}, headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303 and file_store.get_site("ex") is None


def test_validation_errors_are_shown(client, file_store):
    login(client)
    bad = {**SITE, "key": "Bad Key!", "form_domains": "https://example.com", "seeds": "https://elsewhere.com/x",
           "max_pages": "0"}
    r = client.post("/admin/sites", data=bad, headers=ORIGIN)
    assert r.status_code == 400
    for msg in ("Key:", "is not a hostname", "outside the allowed prefixes", "between 1 and 5000"):
        assert msg in r.text
    assert file_store.list_sites() == {}


def test_cross_origin_writes_rejected(client, file_store):
    login(client)
    r = client.post("/admin/sites", data=SITE, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/admin/sites", data=SITE)  # no Origin/Referer at all
    assert r.status_code == 403
    assert file_store.list_sites() == {}


def test_job_endpoint_starts_and_reports(client, file_store, monkeypatch):
    from app import refresh
    login(client)
    client.post("/admin/sites", data=SITE, headers=ORIGIN)
    started = {}
    monkeypatch.setattr(refresh, "start_job", lambda site, kind, triggered_by: started.update(site=site, kind=kind) or 1)
    r = client.post("/admin/sites/ex/jobs", data={"kind": "check"}, headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303 and started == {"site": "ex", "kind": "check"}
    jid = file_store.create_job("ex", "check")
    assert client.get(f"/admin/api/jobs/{jid}").json()["status"] == "queued"


def test_help_rate_limit(client, file_store, monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT_FAST", (3, 60))
    body = {"hostname": "unknown.example", "use_llm": False, "field": {"label": "Email"}}
    codes = []
    for i in range(5):
        body["field"]["label"] = f"Email {i}"   # distinct requests (cache hits are not rate-limited)
        codes.append(client.post("/help", json=body, headers={"x-forwarded-for": "1.2.3.4"}).status_code)
    assert codes == [200, 200, 200, 429, 429]
    # A different client (right-most X-Forwarded-For entry) has its own budget.
    assert client.post("/help", json=body, headers={"x-forwarded-for": "9.9.9.9"}).status_code == 200
    # Spoofed left-most entries don't help.
    body["field"]["label"] = "Email new"
    assert client.post("/help", json=body, headers={"x-forwarded-for": "5.5.5.5, 1.2.3.4"}).status_code == 429


def test_public_pages_render(client):
    for path, text in (("/", "Supported sites"), ("/privacy", "Privacy policy"), ("/demo/", "Demo forms")):
        r = client.get(path)
        assert r.status_code == 200 and text in r.text, path


def test_admin_errors_are_html_and_api_errors_stay_json(client, file_store):
    login(client)
    r = client.get("/admin/sites/missing")
    assert r.status_code == 404 and "text/html" in r.headers["content-type"] and "no site with that key" in r.text
    r = client.get("/admin/api/jobs/999")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
