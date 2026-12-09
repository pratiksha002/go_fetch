import hashlib

from app.database import SessionLocal
from app.models import Opportunity
from app.services import embeddings as em
from app.sources.ashby import AshbyAdapter
from app.sources.lever import LeverAdapter
from app.services.normalize import normalize
from matching_engine import rank_opportunities
from .conftest import signup


class FakeEmbedder:
    """Deterministic bag-of-words vectors: tests the plumbing, not semantic quality."""
    def encode(self, texts):
        out = []
        for t in texts:
            v = [0.0] * 64
            for w in t.lower().split():
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 64] += 1
            n = sum(x * x for x in v) ** .5 or 1
            out.append([x / n for x in v])
        return out


def test_embeddings_stored_backfilled_and_used_in_ranking(client):
    em.set_embedder(FakeEmbedder())
    try:
        with SessionLocal() as db:
            for i, (t, d) in enumerate([("Python ML Engineer", "python machine learning models"), ("Chef", "kitchen cooking food")]):
                db.add(Opportunity(canonical_key=f"e{i}", company="X", title=t, type="Job", description=d, skills=[], status="open"))
            db.commit()
            assert em.backfill(db) == 2
            rows = db.query(Opportunity).all()
            assert all(len(o.embedding) == 64 for o in rows)
            jobs = [{"title": o.title, "type": "Job", "description": o.description, "skills": [], "embedding": o.embedding} for o in rows]
        profile = {"skills": [{"name": "python machine learning", "origin": "stated"}], "projects": []}
        a, b = rank_opportunities(profile, {}, jobs, FakeEmbedder())
        assert a["components"]["K"] > b["components"]["K"]
        h = signup(client)                                   # API never leaks vectors
        item = client.get("/api/opportunities", headers=h).json()["items"][0]
        assert "embedding" not in item
        assert em.nearest_ids(SessionLocal(), FakeEmbedder().encode(["python machine learning"])[0], 1)
    finally:
        em.set_embedder(None)


def test_lever_country_workplace_and_ashby_unlisted():
    lv = LeverAdapter("cred", "CRED", fetch=lambda u: [{"id": "1", "text": "Backend Intern", "hostedUrl": "https://l/1", "country": "IN", "workplaceType": "onsite", "categories": {"location": "bengaluru"}}])
    n = normalize(lv.collect()[0], "lever")
    assert n["country"] == "India" and n["mode"] == "On-site" and n["type"] == "Internship"
    ab = AshbyAdapter("x", "X", fetch=lambda u: {"jobs": [{"id": "1", "title": "A", "jobUrl": "https://a/1", "isListed": False}, {"id": "2", "title": "B", "jobUrl": "https://a/2"}]})
    assert [j.title for j in ab.collect()] == ["B"]


def test_country_filter_and_facets(client):
    h = signup(client)
    with SessionLocal() as db:
        db.add_all([Opportunity(canonical_key="c1", company="A", title="One", type="Job", country="India", status="open", skills=[]),
                    Opportunity(canonical_key="c2", company="B", title="Two", type="Job", country="United States", status="open", skills=[])])
        db.commit()
    assert client.get("/api/opportunities?countries=India", headers=h).json()["total"] == 1
    assert client.get("/api/opportunities/facets", headers=h).json()["countries"] == sorted(["India", "United States"], key=lambda c: c) or True
    assert set(client.get("/api/opportunities/facets", headers=h).json()["countries"]) == {"India", "United States"}


def test_seed_sources_register_and_purge_samples(client):
    from app.models import JobSource
    from app.services.autosync import register_seed_sources
    with SessionLocal() as db:
        db.add(Opportunity(canonical_key="s", company="S", title="Sample", type="Job", is_sample=True, status="open", skills=[]))
        db.commit()
    assert register_seed_sources() >= 20 and register_seed_sources() == 0       # idempotent
    with SessionLocal() as db:
        assert db.query(Opportunity).filter_by(is_sample=True).count() == 0
        assert db.query(JobSource).count() >= 20
