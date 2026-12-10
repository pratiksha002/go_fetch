import asyncio

import httpx
import pytest

from app.services import http
from app.services.http import SourceError
from app.services.normalize import normalize
from app.sources.breezy import BreezyAdapter
from app.sources.recruitee import RecruiteeAdapter
from app.sources.teamtailor import TeamtailorAdapter
from app.sources.workable import WorkableAdapter
from app.sources.workday import WorkdayAdapter


def run(c):
    return asyncio.run(c)


WORKABLE = {"jobs": [
    {"id": "A1", "shortcode": "A1", "title": "Data Science Intern", "url": "https://apply.workable.com/j/A1", "published_on": "2026-11-01",
     "created_at": "2026-11-01T00:00:00Z", "description": "<p>Python and SQL</p>", "full_description": "<p>Pandas</p>",
     "location": {"location_str": "Pune, India", "telecommuting": False, "workplace_type": "hybrid"}},
    {"id": "A2", "title": "Remote Engineer", "shortlink": "https://apply.workable.com/j/A2", "published_on": "2026-11-02",
     "location": {"location_str": "Berlin, Germany", "telecommuting": True}},
    {"id": "A3", "title": "Draft role", "url": "https://x/3", "state": "Maharashtra"},            # region in state, no published_on -> skipped
    {"title": "", "url": "https://x/4", "published_on": "2026-11-01"},                              # no title -> skipped
]}


def test_workable_parses_and_normalizes():
    jobs = run(WorkableAdapter("hf", "Hugging Face", fetch=lambda u: WORKABLE).fetch_jobs())
    assert [j.external_id for j in jobs] == ["A1", "A2"]
    n = normalize(jobs[0], "workable")
    assert n["type"] == "Internship" and n["mode"] == "Hybrid" and n["country"] == "India" and n["city"] == "Pune"
    assert {"Python", "SQL", "Pandas"} <= set(n["skills"])
    assert normalize(jobs[1], "workable")["mode"] == "Remote"


def test_workable_url_through_real_http_stack():
    seen = []

    def h(req):
        seen.append(str(req.url))
        return httpx.Response(200, json=WORKABLE)
    http.set_transport(httpx.MockTransport(h))
    try:
        assert len(run(WorkableAdapter("huggingface", "HF").fetch_jobs())) == 2
        assert seen == ["https://apply.workable.com/api/v1/widget/accounts/huggingface?details=true"]
        http.set_transport(httpx.MockTransport(lambda r: httpx.Response(404)))
        ok, msg = run(WorkableAdapter("nope", "X").validate_source())
        assert ok is False and "not_found" in msg
    finally:
        http.set_transport(None)


RECRUITEE = {"offers": [
    {"id": 1, "title": "Backend Engineer", "status": "published", "careers_url": "https://bunq.recruitee.com/o/backend",
     "city": "Amsterdam", "country": "Netherlands", "country_code": "NL", "remote": False, "hybrid": True,
     "employment_type_code": "fulltime_permanent", "description": "<p>Python APIs</p>", "requirements": "<p>SQL</p>",
     "published_at": "2026-10-01 10:00:00 UTC"},
    {"id": 2, "title": "Old role", "status": "archived", "careers_url": "https://bunq.recruitee.com/o/old"},
    {"id": 3, "position": "Remote Analyst", "status": "published", "careers_apply_url": "https://bunq.recruitee.com/o/a/apply",
     "city": "remote", "country": "Poland", "country_code": "PL", "remote": True},
]}


def test_recruitee_parses_status_and_workplace():
    jobs = run(RecruiteeAdapter("bunq", "bunq", fetch=lambda u: RECRUITEE).fetch_jobs())
    assert [j.external_id for j in jobs] == ["1", "3"]
    a, b = (normalize(j, "recruitee") for j in jobs)
    assert a["mode"] == "Hybrid" and a["country"] == "Netherlands" and "Python" in a["skills"]
    assert b["mode"] == "Remote" and b["title"] == "Remote Analyst"


TEAMTAILOR = """<?xml version="1.0"?>
<rss version="2.0" xmlns:tt="https://teamtailor.com/locations"><channel><title>Jobs</title>
<item><guid>abc-1</guid><title>Software Engineering Intern</title><link>https://polestar.teamtailor.com/jobs/1-intern</link>
<pubDate>Mon, 02 Nov 2026 09:00:00 +0000</pubDate><description>&lt;p&gt;Build with Python and React&lt;/p&gt;</description>
<remoteStatus>hybrid</remoteStatus><tt:department>Engineering</tt:department>
<tt:locations><tt:location><tt:city>Gothenburg</tt:city><tt:country>Sweden</tt:country></tt:location></tt:locations></item>
<item><guid>abc-2</guid><title>No link</title></item></channel></rss>"""


def test_teamtailor_rss_and_xml_safety():
    jobs = run(TeamtailorAdapter("polestar", "Polestar", fetch=lambda u: TEAMTAILOR).fetch_jobs())
    assert len(jobs) == 1
    n = normalize(jobs[0], "teamtailor")
    assert n["type"] == "Internship" and n["mode"] == "Hybrid" and n["country"] == "Sweden" and {"Python", "React"} <= set(n["skills"])
    assert jobs[0].published_at and jobs[0].extra["department"] == "Engineering"
    evil = '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "x"><!ENTITY b "&a;&a;">]><rss><channel><item><title>&b;</title></item></channel></rss>'
    with pytest.raises(Exception):                                   # entity expansion is rejected, not expanded
        run(TeamtailorAdapter("x", "X", fetch=lambda u: evil).fetch_jobs())
    with pytest.raises(SourceError) as e:
        run(TeamtailorAdapter("x", "X", fetch=lambda u: "<not xml").fetch_jobs())
    assert e.value.kind == "parse"


BREEZY = [{"id": "e59f", "name": "Data Analyst Intern", "url": "https://acme.breezy.hr/p/e59f-data", "published_date": "2026-11-03T00:00:00.000Z",
           "type": {"name": "Internship"}, "location": {"name": "Mumbai, MH", "city": "Mumbai", "country": {"name": "India"}, "is_remote": False},
           "department": "Data"},
          {"id": "x", "name": "", "url": "https://acme.breezy.hr/p/x"}]


def test_breezy():
    jobs = run(BreezyAdapter("acme", "Acme", fetch=lambda u: BREEZY).fetch_jobs())
    assert len(jobs) == 1 and jobs[0].employment_type == "Internship"
    assert normalize(jobs[0], "breezy")["type"] == "Internship"
    assert run(BreezyAdapter("acme", "Acme", fetch=lambda u: {"error": "x"}).fetch_jobs()) == []     # unexpected shape -> empty, no crash


def test_workday_paginates_and_stops():
    pages = {0: [{"title": f"Eng {i}", "externalPath": f"/job/Pune/Eng-{i}_JR{i}", "locationsText": "Pune, India"} for i in range(20)],
             20: [{"title": f"Eng {i}", "externalPath": f"/job/Pune/Eng-{i}_JR{i}", "locationsText": "Pune, India"} for i in range(20, 25)]}
    calls = []

    def fetch(url, json=None):
        calls.append((url, json["offset"]))
        return {"total": 25, "jobPostings": pages[json["offset"]]}
    jobs = run(WorkdayAdapter("acme|wd5|External", "Acme", fetch=fetch).fetch_jobs())
    assert len(jobs) == 25 and [c[1] for c in calls] == [0, 20]
    assert calls[0][0] == "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/External/jobs"
    assert jobs[0].url == "https://acme.wd5.myworkdayjobs.com/External/job/Pune/Eng-0_JR0" and jobs[0].external_id == "JR0"
    with pytest.raises(SourceError) as e:
        run(WorkdayAdapter("badformat", "X").fetch_jobs())
    assert e.value.kind == "config"


def test_old_database_is_upgraded_in_place(tmp_path, monkeypatch):
    import sqlalchemy as sa
    url = f"sqlite:///{tmp_path}/old.db"
    eng = sa.create_engine(url)
    with eng.begin() as c:       # the schema as shipped before this milestone
        c.execute(sa.text("CREATE TABLE job_sources (id INTEGER PRIMARY KEY, company VARCHAR(200), website VARCHAR(300), career_url VARCHAR(500), "
                          "ats VARCHAR(30), ats_id VARCHAR(120), frequency_hours INTEGER, last_success DATETIME, next_sync DATETIME, "
                          "health VARCHAR(20), last_error TEXT)"))
        c.execute(sa.text("INSERT INTO job_sources (company, ats, ats_id, frequency_hours, health) VALUES ('Old', 'lever', 'old', 24, 'ok')"))
    import app.database as dbm
    monkeypatch.setattr(dbm, "engine", eng)
    dbm.prepare_schema()
    with eng.connect() as c:
        row = c.execute(sa.text("SELECT company, source_type, enabled, consecutive_failures FROM job_sources")).one()
    assert tuple(row) == ("Old", "board", 1, 0)
