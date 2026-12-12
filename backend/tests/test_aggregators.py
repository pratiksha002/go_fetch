import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.config import settings
from app.database import SessionLocal
from app.models import JobSource, Opportunity, OpportunitySource, SyncRun
from app.services import http
from app.services.http import SourceError
from app.services.scheduler import run_due
from app.services.sync import sync_source
from app.sources import REGISTRY
from app.sources.adzuna import AdzunaAdapter
from app.sources.jooble import JoobleAdapter
from app.sources.theirstack import TheirStackAdapter
from .conftest import signup


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setattr(settings, "theirstack_api_key", "ts-test-key")
    monkeypatch.setattr(settings, "adzuna_app_id", "id1")
    monkeypatch.setattr(settings, "adzuna_app_key", "key1")
    monkeypatch.setattr(settings, "adzuna_terms_accepted", True)
    monkeypatch.setattr(settings, "jooble_api_key", "jb-key")
    yield
    http.set_transport(None)


def ts_job(i, **kw):
    return {"id": i, "job_title": f"Data Intern {i}", "company": "Acme", "url": f"https://www.linkedin.com/jobs/view/{i}",
            "final_url": f"https://acme.example/careers/{i}", "source_url": f"https://www.linkedin.com/jobs/view/{i}",
            "description": "Python and SQL work", "location": "Pune", "long_location": "Pune, Maharashtra, India", "country_code": "IN",
            "remote": False, "hybrid": True, "employment_statuses": ["internship"], "date_posted": "2026-12-01", "closed_at": None, **kw}


def serve(handler):
    http.set_transport(httpx.MockTransport(handler))


def test_theirstack_request_shape_parsing_attribution_and_credits():
    seen = []

    def h(req):
        seen.append((str(req.url), req.headers["authorization"], json.loads(req.content)))
        return httpx.Response(200, json={"data": [ts_job(1), ts_job(2, closed_at="2026-12-05T00:00:00Z"), ts_job(3, final_url=None)], "metadata": {}})
    serve(h)
    a = TheirStackAdapter("q", "TS", config={"filters": {"job_country_code_or": ["IN"], "employment_statuses_or": ["internship"]}, "page_size": 25})
    jobs = asyncio.run(a.fetch_jobs())
    url, auth, body = seen[0]
    assert url == "https://api.theirstack.com/v1/jobs/search" and auth == "Bearer ts-test-key"
    assert body["job_country_code_or"] == ["IN"] and body["posted_at_max_age_days"] == 30 and body["limit"] == 25   # a date filter is always sent
    assert [j.external_id for j in jobs] == ["1", "3"]                         # the closed job is skipped
    assert jobs[0].url == "https://acme.example/careers/1"                    # company page preferred over the board link
    assert jobs[1].url == "https://www.linkedin.com/jobs/view/3"              # falls back to the original
    assert jobs[0].extra["origin"] == "linkedin.com" and jobs[0].extra["country"] == "IN"
    assert a.usage == {"requests": 1, "credits": 3.0}                          # 1 credit per job returned, closed ones included
    assert a.next_state["discovered_at_gte"]


def test_theirstack_incremental_budget_pagination_and_errors():
    bodies = []

    def h(req):
        b = json.loads(req.content)
        bodies.append(b)
        n = b["limit"]
        return httpx.Response(200, json={"data": [ts_job(b["page"] * 100 + i) for i in range(n)]})
    serve(h)
    a = TheirStackAdapter("q", "TS", config={"filters": {}, "page_size": 25, "max_results": 60, "max_pages": 10})
    a.state = {"discovered_at_gte": "2026-12-10T00:00:00Z"}
    jobs = asyncio.run(a.fetch_jobs())
    assert len(jobs) == 60 and [b["limit"] for b in bodies] == [25, 25, 10]    # never asks for more than the budget
    assert all(b["discovered_at_gte"] == "2026-12-10T00:00:00Z" and "posted_at_max_age_days" not in b for b in bodies)
    a2 = TheirStackAdapter("q", "TS"); a2.budget_remaining = 0
    with pytest.raises(SourceError) as e:
        asyncio.run(a2.fetch_jobs())
    assert e.value.kind == "budget"
    settings.theirstack_api_key = ""
    with pytest.raises(SourceError) as e:
        asyncio.run(TheirStackAdapter("q", "TS").fetch_jobs())
    assert e.value.kind == "config"
    settings.theirstack_api_key = "ts-test-key"
    serve(lambda r: httpx.Response(402))
    with pytest.raises(SourceError):                                           # out of credits at the provider
        asyncio.run(TheirStackAdapter("q", "TS").fetch_jobs())


def test_adzuna_url_params_terms_and_parsing():
    seen = []

    def h(req):
        seen.append(req.url)
        return httpx.Response(200, json={"count": 1, "results": [{"id": "9", "title": "<b>Backend</b> Intern", "redirect_url": "https://www.adzuna.in/land/ad/9",
                                                                   "company": {"display_name": "Zeta"}, "location": {"display_name": "Mumbai, Maharashtra"},
                                                                   "description": "Build APIs", "created": "2026-12-02T10:00:00Z", "contract_time": "full_time"}]})
    serve(h)
    jobs = asyncio.run(AdzunaAdapter("q", "Adzuna", config={"country": "in", "what": "intern", "pages": 3}).fetch_jobs())
    u = seen[0]
    assert u.path == "/v1/api/jobs/in/search/1" and u.params["what"] == "intern" and u.params["app_id"] == "id1" and len(seen) == 1   # short page stops paging
    assert jobs[0].title == "Backend Intern" and jobs[0].company == "Zeta" and jobs[0].extra["country"] == "in"
    settings.adzuna_terms_accepted = False
    with pytest.raises(SourceError) as e:
        asyncio.run(AdzunaAdapter("q", "Adzuna").fetch_jobs())
    assert e.value.kind == "config" and "TERMS" in str(e.value)


def test_jooble_post_and_parsing():
    seen = []

    def h(req):
        seen.append((str(req.url), json.loads(req.content)))
        return httpx.Response(200, json={"totalCount": 1, "jobs": [{"id": 5, "title": "Data Analyst Intern", "location": "Delhi", "snippet": "SQL <b>reports</b>",
                                                                     "link": "https://in.jooble.org/desc/5", "company": "Initech", "type": "Internship", "updated": "2026-12-03T00:00:00"}]})
    serve(h)
    jobs = asyncio.run(JoobleAdapter("q", "Jooble", config={"keywords": "intern", "location": "India", "pages": 2}).fetch_jobs())
    assert seen[0][0] == "https://jooble.org/api/jb-key" and seen[0][1]["keywords"] == "intern" and seen[0][1]["page"] == "1"
    assert jobs[0].company == "Initech" and jobs[0].description == "SQL reports"


def test_registry_has_aggregators():
    assert {"theirstack", "adzuna", "jooble"} <= set(REGISTRY) and REGISTRY["theirstack"].source_type == "query"


# ---------- sync behaviour for aggregator (query) sources ----------
class Feed:
    def __init__(self, raws, state=None): self.raws, self.next_state, self.usage = raws, state, {"requests": 1, "credits": float(len(raws))}
    async def fetch_jobs(self, query=None): return self.raws


def raw(i, **kw):
    from app.sources.base import RawJob
    base = dict(external_id=str(i), title="Software Engineer Intern", company="Acme Inc.", url=f"https://agg.example/{i}", location="Pune, India",
                description="short snippet", extra={"origin": "linkedin.com"})
    base.update(kw)
    return RawJob(**base)


def test_aggregator_job_matching_a_board_listing_is_attached_not_duplicated(client):
    from app.sources.base import RawJob
    with SessionLocal() as db:
        board = JobSource(company="Acme Inc.", ats="greenhouse", ats_id="acme", source_type="board")
        agg = JobSource(company="TS India", ats="theirstack", ats_id="in", provider="theirstack", source_type="query", config={})
        db.add_all([board, agg]); db.commit()
        sync_source(db, board, Feed([RawJob(external_id="g1", title="Software Engineer Intern", company="Acme Inc.", url="https://acme.example/jobs/1",
                                            location="Pune, India", description="Full description with Python and SQL and details")]))
        r = sync_source(db, agg, Feed([raw(1)]))
        assert r["created"] == 0 and r["updated"] == 1                       # recognised as the same job
        o = db.query(Opportunity).one()
        assert o.description.startswith("Full description")                  # the board's text is not replaced by the snippet
        links = {l.provider: l for l in db.query(OpportunitySource)}
        assert set(links) == {"greenhouse", "theirstack"} and links["theirstack"].confidence == 0.85 and links["theirstack"].origin == "linkedin.com"
        assert links["greenhouse"].confidence == 1.0


def test_aggregator_never_closes_board_jobs_and_ages_out_only_its_own(client):
    from app.sources.base import RawJob
    old = datetime.now(timezone.utc) - timedelta(days=60)
    with SessionLocal() as db:
        board = JobSource(company="Acme Inc.", ats="greenhouse", ats_id="acme", source_type="board")
        agg = JobSource(company="TS India", ats="theirstack", ats_id="in", provider="theirstack", source_type="query", config={"max_age_days": 45})
        db.add_all([board, agg]); db.commit()
        sync_source(db, board, Feed([RawJob(external_id="g1", title="Platform Engineer", company="Acme Inc.", url="https://acme.example/jobs/1", published_at=old)]))
        sync_source(db, agg, Feed([raw(1, company="Other Co", title="Analyst", published_at=old), raw(2, company="Other Co", title="Fresh Analyst",
                                                                                                    url="https://agg.example/2", published_at=datetime.now(timezone.utc))]))
        sync_source(db, agg, Feed([]))                                         # a later, empty result set
        status = {o.title: o.status for o in db.query(Opportunity)}
        assert status["Platform Engineer"] == "open"                           # an empty aggregator result proves nothing about board jobs
        assert status["Analyst"] == "closed" and status["Fresh Analyst"] == "open"   # old aggregator-only job aged out


def test_state_cursor_usage_and_monthly_cap_through_the_scheduler(client, monkeypatch):
    calls = []

    class Conn(TheirStackAdapter):
        async def fetch_jobs(self, query=None):
            calls.append((dict(self.state), self.budget_remaining))
            self.usage["credits"] += 3
            self.usage["requests"] += 1
            self.next_state = {"discovered_at_gte": "2026-12-11T00:00:00Z"}
            return [raw(i) for i in range(3)]
    REGISTRY["theirstack"] = Conn
    monkeypatch.setattr(settings, "theirstack_monthly_credit_cap", 5)
    try:
        with SessionLocal() as db:
            s = JobSource(company="TS", ats="theirstack", ats_id="in", provider="theirstack", source_type="query", config={}, frequency_hours=1)
            db.add(s); db.commit()
            run_due(db)
            db.refresh(s)
            assert s.state == {"discovered_at_gte": "2026-12-11T00:00:00Z"} and calls[0] == ({}, 5.0)
            run = db.query(SyncRun).one()
            assert run.credits == 3.0 and run.requests == 1
            s.next_sync = None; db.commit()
            run_due(db)
            assert calls[1] == ({"discovered_at_gte": "2026-12-11T00:00:00Z"}, 2.0)   # cursor reused; only 2 credits left this month
    finally:
        REGISTRY["theirstack"] = TheirStackAdapter


def test_admin_usage_endpoint_reports_credits_cap_and_cost(client):
    adm = signup(client, "admin@example.com")
    with SessionLocal() as db:
        s = JobSource(company="TS", ats="theirstack", ats_id="in", provider="theirstack", source_type="query")
        db.add(s); db.commit()
        db.add(SyncRun(source_id=s.id, status="ok", fetched=40, credits=40, requests=2)); db.commit()
    r = client.get("/api/admin/usage", headers=adm).json()["items"][0]
    assert r["provider"] == "theirstack" and r["credits"] == 40 and r["credits_remaining"] == settings.theirstack_monthly_credit_cap - 40
    assert r["estimated_cost_usd"] == round(40 * settings.theirstack_credit_price_usd, 2)


def test_query_seeds_register_only_with_credentials(client, monkeypatch):
    from app.services.autosync import register_seed_sources
    monkeypatch.setattr(settings, "adzuna_terms_accepted", False)
    monkeypatch.setattr(settings, "jooble_api_key", "")
    register_seed_sources()
    with SessionLocal() as db:
        providers = {s.provider for s in db.query(JobSource).filter(JobSource.source_type == "query")}
    assert providers == {"theirstack"}                                          # adzuna lacks terms acceptance, jooble lacks a key


def test_jooble_host_is_configurable(monkeypatch):
    seen = []
    serve(lambda r: seen.append(str(r.url)) or httpx.Response(200, json={"jobs": []}))
    monkeypatch.setattr(settings, "jooble_host", "in.jooble.org")
    asyncio.run(JoobleAdapter("q", "Jooble", config={"keywords": "intern"}).fetch_jobs())
    assert seen == ["https://in.jooble.org/api/jb-key"]


def test_adzuna_listings_carry_attribution_in_the_api(client):
    h = signup(client)
    with SessionLocal() as db:
        db.add_all([Opportunity(canonical_key="a1", company="Zeta", title="Intern", type="Internship", status="open", skills=[], source_name="adzuna"),
                    Opportunity(canonical_key="a2", company="Acme", title="Dev", type="Job", status="open", skills=[], source_name="Acme")])
        db.commit()
    items = {i["company"]: i for i in client.get("/api/opportunities", headers=h).json()["items"]}
    assert items["Zeta"]["attribution"]["label"] == "Adzuna" and items["Zeta"]["attribution"]["url"].startswith("https://www.adzuna")
    assert items["Acme"]["attribution"] is None


def test_health_reports_what_was_loaded_without_secrets(client):
    body = client.get("/api/health").json()
    cfg = body["config"]
    assert body["status"] == "ok" and cfg["providers_active"] == {"theirstack": True, "adzuna": True, "jooble": True}   # the fixture sets all keys
    assert "ts-test-key" not in json.dumps(body) and "key1" not in json.dumps(body)                                     # no secret values, only yes/no
    assert set(cfg) >= {"env_files_found", "misnamed_env_files", "admin_emails_configured", "embeddings", "secret_key_is_default"}
    settings.health_details = False
    try:
        assert client.get("/api/health").json() == {"status": "ok"}
    finally:
        settings.health_details = True


def test_env_file_is_found_from_backend_folder_regardless_of_cwd():
    from app.config import ENV_FILES
    from pathlib import Path
    assert any(Path(p).parent.name == "backend" for p in ENV_FILES) and ENV_FILES[-1] == ".env"


def test_admin_overview_and_me_flag(client):
    h, adm = signup(client, "user@example.com"), signup(client, "admin@example.com")
    assert client.get("/api/me", headers=h).json()["is_admin"] is False and client.get("/api/me", headers=adm).json()["is_admin"] is True
    assert client.get("/api/admin/overview", headers=h).status_code == 403
    with SessionLocal() as db:
        ok = JobSource(company="Good", ats="greenhouse", ats_id="g", health="ok")
        bad = JobSource(company="Bad", ats="greenhouse", ats_id="b", health="failing", last_error="not_found: HTTP 404")
        off = JobSource(company="Off", ats="lever", ats_id="o", enabled=False)
        pend = JobSource(company="Pend", ats="lever", ats_id="p", approval="pending", enabled=False)
        db.add_all([ok, bad, off, pend]); db.flush()
        o = Opportunity(canonical_key="x", company="Good", title="Dev", type="Job", status="open", skills=[])
        db.add(o); db.flush()
        db.add_all([OpportunitySource(opportunity_id=o.id, source_id=ok.id, provider="greenhouse", url="https://g/1"),
                    OpportunitySource(opportunity_id=o.id, source_id=ok.id, provider="theirstack", origin="linkedin.com", url="https://l/1", external_id="9"),
                    SyncRun(source_id=ok.id, status="ok", fetched=12, created=3)])
        db.commit()
    d = client.get("/api/admin/overview", headers=adm).json()
    assert d["summary"] == {"ok": 1, "failing": 1, "disabled": 1, "pending": 1}
    good = next(s for s in d["sources"] if s["company"] == "Good")
    assert good["last_run"]["fetched"] == 12 and next(s for s in d["sources"] if s["company"] == "Bad")["last_error"].startswith("not_found")
    assert d["counts"]["open_listings"] == 1 and {"name": "linkedin.com", "count": 1} in d["counts"]["by_origin"]
    assert {c["name"] for c in d["counts"]["by_provider"]} == {"greenhouse", "theirstack"}


def test_login_response_includes_admin_flag(client):
    signup(client, "admin@example.com")
    r = client.post("/api/auth/login", json={"email": "admin@example.com", "password": "password123"}).json()
    assert r["user"]["is_admin"] is True


def test_budget_exhaustion_pauses_until_next_month_without_counting_as_a_failure(client, monkeypatch):
    from datetime import datetime, timezone
    monkeypatch.setattr(settings, "theirstack_monthly_credit_cap", 10)
    with SessionLocal() as db:
        s = JobSource(company="TS", ats="theirstack", ats_id="in", provider="theirstack", source_type="query", config={})
        db.add(s); db.flush()
        db.add(SyncRun(source_id=s.id, status="ok", credits=10)); db.commit()       # the whole cap is already used
        r = sync_source(db, s)
        assert r["ok"] is False
        assert s.health == "paused" and s.consecutive_failures == 0 and "cap reached" in s.last_error
        nxt = s.next_sync.replace(tzinfo=timezone.utc)
        assert nxt.day == 1 and nxt > datetime.now(timezone.utc)


def test_overview_has_config_and_embedding_coverage(client):
    adm = signup(client, "admin@example.com")
    with SessionLocal() as db:
        db.add(JobSource(company="TS", ats="theirstack", ats_id="in", provider="theirstack", source_type="query", config={"max_results": 20}))
        db.add_all([Opportunity(canonical_key="e1", company="A", title="T", type="Job", status="open", skills=[], embedding=[0.1, 0.2]),
                    Opportunity(canonical_key="e2", company="A", title="U", type="Job", status="open", skills=[])]); db.commit()
    d = client.get("/api/admin/overview", headers=adm).json()
    assert d["sources"][0]["config"] == {"max_results": 20} and d["counts"]["embedded"] == 1 and d["counts"]["open_listings"] == 2
    sid = d["sources"][0]["id"]
    r = client.patch(f"/api/admin/sources/{sid}", json={"frequency_hours": 168, "config": {"max_results": 15}}, headers=adm).json()
    assert r["frequency_hours"] == 168
    assert client.get("/api/admin/overview", headers=adm).json()["sources"][0]["config"] == {"max_results": 15}


def _two_countries(db, **kw):
    for c in ("United States", "India"):                      # inserted US first so a plain tie would not favour India
        db.add(Opportunity(canonical_key=f"p-{c}", company=f"Co {c}", title="Data Analyst", type="Job", mode="On-site", country=c,
                           skills=["Python", "SQL"], description="python and sql analysis", status="open", apply_url="https://x"))
    db.commit()


def test_home_country_is_listed_first_but_nothing_is_hidden(client):
    h = signup(client)
    client.put("/api/profile", json={"data": {"skills": [{"name": "Python"}, {"name": "SQL"}]}}, headers=h)
    with SessionLocal() as db:
        _two_countries(db)
    r = client.get("/api/opportunities", headers=h).json()
    assert [i["country"] for i in r["items"]] == ["India", "United States"] and r["total"] == 2 and r["priority_country"] == "India"
    scores = {i["country"]: i["match"]["score"] for i in r["items"]}
    assert scores["India"] == scores["United States"]                                      # the shown score is not inflated
    assert client.get("/api/recommendations", headers=h).json()["items"][0]["country"] == "India"
    assert client.get("/api/opportunities?sort=pay", headers=h).json()["priority_country"] == ""   # explicit sorts ignore it


def test_user_can_change_or_clear_the_priority_country(client):
    h = signup(client)
    client.put("/api/profile", json={"data": {"skills": [{"name": "Python"}, {"name": "SQL"}]}}, headers=h)
    with SessionLocal() as db:
        _two_countries(db)
    client.put("/api/preferences", json={"data": {"home_country": "United States"}}, headers=h)
    assert client.get("/api/opportunities", headers=h).json()["items"][0]["country"] == "United States"
    client.put("/api/preferences", json={"data": {"home_country": ""}}, headers=h)
    r = client.get("/api/opportunities", headers=h).json()
    assert r["priority_country"] == "" and r["total"] == 2                                    # cleared: plain ranking


def test_digest_lists_home_country_first(client, monkeypatch):
    import app.services.email as em
    h = signup(client)
    with SessionLocal() as db:
        _two_countries(db)
        from app.models import User
        u = db.query(User).one()
        top = em.build_digest(db, u)
        assert [o.country for o, _ in top] == ["India", "United States"]
