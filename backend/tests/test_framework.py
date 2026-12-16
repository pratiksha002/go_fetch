import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.database import SessionLocal
from app.models import JobSource, Opportunity, SyncRun
from app.services import http
from app.services.http import SourceError
from app.services.scheduler import claim_due, run_due
from app.sources import REGISTRY, get_connector
from app.sources.base import BaseJobSource, RawJob


@pytest.fixture(autouse=True)
def fast_http():
    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)
    http.set_sleep(fake_sleep)
    yield sleeps
    http.set_transport(None)
    http.set_sleep(asyncio.sleep)


def mock(handler):
    http.set_transport(httpx.MockTransport(handler))


def test_retries_server_errors_then_succeeds(fast_http):
    calls = []

    def h(req):
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else httpx.Response(200, json={"ok": 1})
    mock(h)
    assert asyncio.run(http.get_json("https://x.test/a")) == {"ok": 1}
    assert len(calls) == 3 and len(fast_http) == 2        # two backoff waits


def test_rate_limit_honours_retry_after(fast_http):
    n = []
    mock(lambda r: httpx.Response(429, headers={"retry-after": "7"}) if not n.append(1) and len(n) == 1 else httpx.Response(200, json=[]))
    asyncio.run(http.get_json("https://x.test/a"))
    assert fast_http == [7.0]


@pytest.mark.parametrize("status,kind", [(401, "auth"), (403, "auth"), (404, "not_found"), (418, "config")])
def test_permanent_errors_are_not_retried(status, kind, fast_http):
    calls = []
    mock(lambda r: calls.append(1) or httpx.Response(status))
    with pytest.raises(SourceError) as e:
        asyncio.run(http.get_json("https://x.test/a"))
    assert e.value.kind == kind and len(calls) == 1 and not fast_http


def test_gives_up_after_retries_and_network_errors_are_classified():
    def boom(req):
        raise httpx.ConnectTimeout("slow")
    mock(boom)
    with pytest.raises(SourceError) as e:
        asyncio.run(http.get_json("https://x.test/a", retries=2))
    assert e.value.kind == "network"


def test_registry_and_contract():
    assert {"greenhouse", "lever", "ashby", "workable", "recruitee", "teamtailor", "breezy", "workday"} <= set(REGISTRY)
    assert issubclass(get_connector("workable"), BaseJobSource)
    with pytest.raises(ValueError):
        get_connector("nope")


class Stub(BaseJobSource):
    provider = "stub"

    async def fetch_jobs(self, query=None):
        if self.ats_id == "boom":
            raise RuntimeError("connector bug")
        return [RawJob(external_id="1", title="Dev", company=self.company, url="https://s/1")]


def _add(db, ats_id, **kw):
    s = JobSource(company=ats_id, ats="stub", ats_id=ats_id, provider="stub", **kw)
    db.add(s)
    db.commit()
    return s


def test_lease_prevents_double_claim_and_expires(client):
    REGISTRY["stub"] = Stub
    with SessionLocal() as a, SessionLocal() as b:
        _add(a, "one")
        first = claim_due(a)
        assert len(first) == 1
        assert claim_due(b) == []                                   # second worker gets nothing
        later = datetime.now(timezone.utc) + timedelta(seconds=2000)
        assert len(claim_due(b, now=later)) == 1                    # expired lease can be reclaimed (crashed worker)


def test_failures_are_isolated_backed_off_and_recorded(client):
    REGISTRY["stub"] = Stub
    with SessionLocal() as db:
        ok, bad = _add(db, "good"), _add(db, "boom")
        results = run_due(db)
        assert {r["source"]: r["ok"] for r in results} == {"good": True, "boom": False}
        db.refresh(ok); db.refresh(bad)
        assert ok.health == "ok" and ok.consecutive_failures == 0 and ok.locked_until is None
        assert bad.health == "failing" and bad.consecutive_failures == 1 and bad.locked_until is None
        assert db.query(Opportunity).count() == 1                    # the good source still synced
        runs = {r.source_id: r for r in db.query(SyncRun)}
        assert runs[ok.id].status == "ok" and runs[ok.id].fetched == 1 and runs[ok.id].created == 1
        assert runs[bad.id].status == "failed" and "connector bug" in runs[bad.id].error
        assert run_due(db) == []                                     # nothing due until next_sync


def test_provenance_records_provider(client):
    REGISTRY["stub"] = Stub
    with SessionLocal() as db:
        _add(db, "good")
        run_due(db)
        from app.models import OpportunitySource
        link = db.query(OpportunitySource).one()
        assert link.provider == "stub" and link.first_seen and link.confidence == 1.0


# ---- regressions from a real run: duplicate ids in one fetch, and a crash that must not stop the cycle ----
def test_a_job_repeated_within_one_fetch_does_not_crash_the_sync(client):
    from app.models import OpportunitySource
    from app.services.sync import sync_source

    class Dup:
        async def fetch_jobs(self, query=None):
            r = RawJob(external_id="777", title="Data Intern", company="Acme", url="https://x/777")
            return [r, RawJob(external_id="777", title="Data Intern", company="Acme", url="https://x/777"),
                    RawJob(external_id="888", title="Data Intern", company="Acme", url="https://x/888")]   # same job under another id: fuzzy match
    with SessionLocal() as db:
        s = JobSource(company="Acme", ats="theirstack", ats_id="q", provider="theirstack", source_type="query")
        db.add(s); db.commit()
        r = sync_source(db, s, Dup())
        assert r["ok"] is True and r["created"] == 1
        assert db.query(OpportunitySource).filter_by(external_id="777").count() == 1
        assert sync_source(db, s, Dup())["ok"] is True                       # and again on the next run


def test_a_database_error_in_one_source_does_not_stop_the_rest_of_the_cycle(client, monkeypatch):
    from sqlalchemy.exc import IntegrityError
    import app.services.scheduler as sched
    REGISTRY["stub"] = Stub
    real = sched.sync_source

    def explode(db, source, *a, **k):
        if source.company == "bad":
            db.add(Opportunity(canonical_key="dup", company="x", title="t", type="Job", skills=[]))
            db.add(Opportunity(canonical_key="dup", company="x", title="t", type="Job", skills=[]))
            db.flush()                                                        # IntegrityError, leaves the session needing a rollback
        return real(db, source, *a, **k)
    monkeypatch.setattr(sched, "sync_source", explode)
    with SessionLocal() as db:
        bad, good = _add(db, "bad", frequency_hours=1), _add(db, "good", frequency_hours=1)
        results = run_due(db)
        assert {r["source"]: r["ok"] for r in results} == {"bad": False, "good": True}
        db.refresh(bad); db.refresh(good)
        assert bad.health == "failing" and "IntegrityError" in bad.last_error and bad.locked_until is None and bad.consecutive_failures == 1
        assert good.health == "ok" and good.locked_until is None
        assert {r.source_id: r.status for r in db.query(SyncRun)} == {bad.id: "failed", good.id: "ok"}
