from app.database import SessionLocal
from app.models import JobSource, Opportunity, EmailLog, User, UserProfile
from app.services.email import send_daily_digest
from app.services.sync import sync_source
from app.sources.base import RawJob
from app.sources.greenhouse import GreenhouseAdapter
from app.sources.lever import LeverAdapter
from app.sources.ashby import AshbyAdapter
from .conftest import signup


class Fake:
    def __init__(self, jobs): self.jobs = jobs
    def collect(self): 
        if isinstance(self.jobs, Exception): raise self.jobs
        return self.jobs


def raw(i, title="Software Engineer Intern", loc="Remote"):
    return RawJob(external_id=str(i), title=title, company="Acme Inc.", url=f"https://acme.test/jobs/{i}", location=loc,
                  description="Python and React. Open to graduates in class of 2027.")


def make_source(db):
    s = JobSource(company="Acme Inc.", ats="greenhouse", ats_id="acme")
    db.add(s); db.commit()
    return s


def test_adapters_parse_public_api_shapes():
    gh = GreenhouseAdapter("acme", "Acme", fetch=lambda u: {"jobs": [{"id": 1, "title": "Dev", "absolute_url": "https://a/1", "location": {"name": "Pune, India"}, "content": "&lt;p&gt;Python&lt;/p&gt;"}]})
    assert gh.collect()[0].description == "Python"
    lv = LeverAdapter("acme", "Acme", fetch=lambda u: [{"id": "x", "text": "Dev", "hostedUrl": "https://l/x", "categories": {"location": "Remote"}, "descriptionPlain": "SQL"}])
    assert lv.collect()[0].location == "Remote"
    ab = AshbyAdapter("acme", "Acme", fetch=lambda u: {"jobs": [{"id": "9", "title": "Dev", "jobUrl": "https://ab/9", "isRemote": True}]})
    assert ab.collect()[0].remote_flag is True


def test_sync_normalizes_dedupes_and_closes(client):
    with SessionLocal() as db:
        s = make_source(db)
        r = sync_source(db, s, Fake([raw(1), raw(2, "Backend Engineer", "Pune, India")]))
        assert r == {"ok": True, "fetched": 2, "created": 2, "updated": 0, "closed": 0, "requests": 0, "credits": 0.0}
        # same listing re-published under a different id: matched by URL/title, not duplicated
        sync_source(db, s, Fake([raw(1), raw(2, "Backend Engineer", "Pune, India")]))
        assert db.query(Opportunity).count() == 2
        o = db.query(Opportunity).filter_by(title="Software Engineer Intern").one()
        assert o.type == "Internship" and o.mode == "Remote" and o.pay_monthly is None and o.grad_years == [2027]
        assert {"Python", "React"} <= set(o.skills)
        sync_source(db, s, Fake([raw(1)]))          # listing 2 vanished
        assert db.query(Opportunity).filter_by(title="Backend Engineer").one().status == "closed"


def test_failed_source_keeps_listings_and_flags_health(client):
    with SessionLocal() as db:
        s = make_source(db)
        sync_source(db, s, Fake([raw(1)]))
        assert sync_source(db, s, Fake(RuntimeError("boom")))["ok"] is False
        assert s.health == "failing" and db.query(Opportunity).filter_by(status="open").count() == 1


def test_digest_is_idempotent_and_retries(client, monkeypatch):
    signup(client)
    import app.services.email as em
    with SessionLocal() as db:
        db.add(Opportunity(canonical_key="d1", company="Acme", title="Dev", type="Job", mode="Remote", description="python", skills=["Python"], apply_url="https://x/1"))
        db.commit()
        u = db.query(User).one()
        db.get(UserProfile, 1).data = {"skills": [{"name": "Python", "origin": "stated"}]}
        db.commit()
        calls = []
        monkeypatch.setattr(em, "send_email", lambda *a: calls.append(a))
        assert send_daily_digest(db, u)["sent"] == 1
        assert send_daily_digest(db, u)["sent"] == 0 and len(calls) == 1      # no duplicate email
        db.query(EmailLog).delete(); db.commit()
        monkeypatch.setattr(em, "send_email", lambda *a: (_ for _ in ()).throw(RuntimeError("smtp down")))
        assert "error" in send_daily_digest(db, u) and db.query(EmailLog).one().status == "failed"
        monkeypatch.setattr(em, "send_email", lambda *a: calls.append(a))
        assert send_daily_digest(db, u)["sent"] == 1                           # failed rows are retried
