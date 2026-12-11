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
