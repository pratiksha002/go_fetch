import httpx
import pytest

from app.config import settings
from app.database import SessionLocal
from app.models import JobSource, Opportunity, OpportunitySource
from app.services import http
from app.services.discovery import detect_board, discover_from_listings, discover_from_pages, links_in
from app.services.scheduler import claim_due
from .conftest import signup


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    async def nosleep(s): pass
    http.set_sleep(nosleep)
    yield
    http.set_transport(None)
    http.set_sleep(__import__("asyncio").sleep)


@pytest.mark.parametrize("url,expected", [
    ("https://boards.greenhouse.io/stripe/jobs/123", ("greenhouse", "stripe")),
    ("https://job-boards.greenhouse.io/Reddit/jobs/9?gh_jid=9", ("greenhouse", "reddit")),
    ("https://boards.greenhouse.io/embed/job_board?for=Airbnb", ("greenhouse", "airbnb")),
    ("https://jobs.lever.co/cred/abc-123/apply", ("lever", "cred")),
    ("https://jobs.ashbyhq.com/notion/uuid", ("ashby", "notion")),
    ("https://apply.workable.com/huggingface/j/ABC/", ("workable", "huggingface")),
    ("https://bunq.recruitee.com/o/backend", ("recruitee", "bunq")),
    ("https://polestar.teamtailor.com/jobs/1-x", ("teamtailor", "polestar")),
    ("https://acme.breezy.hr/p/e59f-data", ("breezy", "acme")),
    ("https://www.linkedin.com/jobs/view/1", None),
    ("https://example.com/careers", None),
    ("https://jobs.lever.co/", None),
    ("https://www.recruitee.com/pricing", None),               # the vendor's own marketing site, not a board
    ("https://a.b.recruitee.com/x", None),
    ("not a url", None), (None, None),
])
def test_detect_board(url, expected):
    assert detect_board(url) == expected


def test_links_in_html_finds_boards_once():
    html = '<a href="https://boards.greenhouse.io/acme/jobs/1">x</a><iframe src="https://boards.greenhouse.io/embed/job_board?for=acme"></iframe><a href="https://x.com">y</a>'
    assert links_in(html) == {("greenhouse", "acme")}


def board_api(known_ok, transient=()):
    def h(req):
        u = str(req.url)
        for slug in transient:
            if f"/boards/{slug}/" in u:
                return httpx.Response(503)
        for slug in known_ok:
            if f"/boards/{slug}/jobs" in u:
                return httpx.Response(200, json={"jobs": [{"id": 1, "title": "Dev", "absolute_url": f"https://boards.greenhouse.io/{slug}/jobs/1"}]})
        return httpx.Response(404)
    http.set_transport(httpx.MockTransport(h))


def add_listing(url, company, key):
    with SessionLocal() as db:
        o = Opportunity(canonical_key=key, company=company, title="Dev", type="Job", status="open", skills=[], apply_url=url)
        db.add(o); db.commit()


def test_listing_urls_reveal_boards_which_are_validated_and_registered(client):
    add_listing("https://boards.greenhouse.io/newco/jobs/5", "NewCo", "a")
    add_listing("https://boards.greenhouse.io/deadco/jobs/6", "DeadCo", "b")
    add_listing("https://boards.greenhouse.io/flaky/jobs/7", "Flaky", "c")
    add_listing("https://www.linkedin.com/jobs/view/8", "LinkedInOnly", "d")
    board_api(known_ok=["newco"], transient=["flaky"])
    with SessionLocal() as db:
        db.add(JobSource(company="Stripe", ats="greenhouse", ats_id="stripe")); db.commit()
        add = discover_from_listings(db)
        assert add["registered"] == ["greenhouse:newco"] and add["rejected"] == ["greenhouse:deadco"] and add["skipped"] == 1
        rows = {s.ats_id: s for s in db.query(JobSource)}
        assert rows["newco"].approval == "approved" and rows["newco"].enabled and rows["newco"].company == "NewCo"
        assert rows["newco"].discovered_from == "https://boards.greenhouse.io/newco/jobs/5"
        assert rows["deadco"].approval == "rejected" and not rows["deadco"].enabled and "not_found" in rows["deadco"].last_error
        assert "flaky" not in rows                                        # a transient failure records nothing, so it is retried later
        again = discover_from_listings(db)
        assert again["registered"] == [] and again["rejected"] == []      # known and rejected boards are not re-validated each cycle


def test_pending_approval_mode_and_scheduler_ignores_unapproved(client, monkeypatch):
    monkeypatch.setattr(settings, "auto_approve_discovered", False)
    add_listing("https://boards.greenhouse.io/newco/jobs/5", "NewCo", "a")
    board_api(known_ok=["newco"])
    with SessionLocal() as db:
        res = discover_from_listings(db)
        assert res["pending"] == ["greenhouse:newco"]
        assert claim_due(db) == []                                        # pending sources never sync
    adm = signup(client, "admin@example.com")
    sid = client.get("/api/admin/sources?approval=pending", headers=adm).json()["items"][0]["id"]
    assert client.post(f"/api/admin/sources/{sid}/approve", headers=adm).json()["approval"] == "approved"
    with SessionLocal() as db:
        assert len(claim_due(db)) == 1                                    # approved: now eligible
    sid2 = sid
    assert client.post(f"/api/admin/sources/{sid2}/reject", headers=adm).json()["enabled"] is False


def test_per_cycle_cap_defers_the_rest(client, monkeypatch):
    for i in range(5):
        add_listing(f"https://boards.greenhouse.io/co{i}/jobs/1", f"Co{i}", f"k{i}")
    board_api(known_ok=[f"co{i}" for i in range(5)])
    with SessionLocal() as db:
        res = discover_from_listings(db, limit=2)
        assert len(res["registered"]) == 2 and res["deferred"] == 3
        assert len(discover_from_listings(db, limit=2)["registered"]) == 2   # the next cycle continues


def page_server(robots, html):
    def h(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text=robots) if robots is not None else httpx.Response(404)
        if req.url.host == "boards-api.greenhouse.io":
            return httpx.Response(200, json={"jobs": []})
        return httpx.Response(200, text=html)
    http.set_transport(httpx.MockTransport(h))


def test_careers_page_scan_respects_robots_txt(client):
    html = '<a href="https://boards.greenhouse.io/acme/jobs/1">Open roles</a>'
    page_server("User-agent: *\nDisallow: /careers", html)
    with SessionLocal() as db:
        res = discover_from_pages(db, ["https://acme.example/careers"])
        assert res["candidates"] == 0 and "robots.txt" in res["errors"]["https://acme.example/careers"]
        assert db.query(JobSource).count() == 0                           # nothing fetched, nothing registered
    page_server("User-agent: *\nDisallow: /private", html)                # allowed path
    with SessionLocal() as db:
        res = discover_from_pages(db, ["https://acme.example/careers"], company="Acme")
        assert res["registered"] == ["greenhouse:acme"]
        assert db.query(JobSource).one().company == "Acme"
    page_server(None, html)                                               # no robots.txt at all = no restrictions
    with SessionLocal() as db:
        assert discover_from_pages(db, ["https://other.example/jobs"])["candidates"] == 1


def test_scan_endpoint_requires_admin(client):
    h = signup(client)
    assert client.post("/api/admin/discovery/scan", json={"urls": ["https://x.example"]}, headers=h).status_code == 403
    assert client.post("/api/admin/discovery/run", headers=h).status_code == 403
