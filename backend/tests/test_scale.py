import random
import time

import numpy as np

from app.api import opportunities
from app.database import SessionLocal
from app.models import JobSource, Opportunity
from app.services import embeddings as em
from app.services.sync import sync_source
from app.sources.base import RawJob
from matching_engine import rank_opportunities
from .conftest import signup


class Det:
    """Deterministic 384-dim embedder (same dimension as MiniLM)."""
    def encode(self, texts):
        out = []
        for t in texts:
            rng = np.random.default_rng(abs(hash(t)) % (2 ** 32))
            v = rng.normal(size=384)
            out.append((v / np.linalg.norm(v)).tolist())
        return out


def _jobs(n, embed):
    rng = np.random.default_rng(1)
    return [{"title": f"Engineer {i}", "type": "Job", "mode": "Remote", "description": "python sql " * 20, "skills": ["Python", "SQL"],
             "embedding": (rng.normal(size=384).tolist() if embed(i) else None)} for i in range(n)]


def test_mixed_embedded_and_unembedded_jobs_rank_together():
    profile = {"skills": [{"name": "Python", "origin": "stated"}], "projects": []}
    ranked = rank_opportunities(profile, {}, _jobs(10, lambda i: i % 2 == 0), Det())
    assert len(ranked) == 10 and all(0 <= r["score"] <= 100 for r in ranked)


def test_ranking_5000_embedded_listings_is_fast():
    profile = {"skills": [{"name": "Python", "origin": "stated"}], "projects": [{"title": "API", "description": "service", "tech": ["Python"]}]}
    jobs = _jobs(5000, lambda i: True)
    t = time.time()
    rank_opportunities(profile, {}, jobs, Det())
    assert time.time() - t < 15           # the pure-Python version took far longer; typically a few seconds here


def test_list_requests_reuse_cached_scores_and_feedback_invalidates(client, monkeypatch):
    h = signup(client)
    with SessionLocal() as db:
        db.add_all([Opportunity(canonical_key=f"s{i}", company=f"C{i}", title=f"Dev {i}", type="Job", mode="Remote", skills=["Python"],
                                description="python", status="open", apply_url="https://x") for i in range(30)])
        db.commit()
    calls = []
    real = opportunities.rank_opportunities
    monkeypatch.setattr(opportunities, "rank_opportunities", lambda *a, **k: calls.append(1) or real(*a, **k))
    for page in (1, 2, 3):
        assert client.get(f"/api/opportunities?page={page}&page_size=10", headers=h).status_code == 200
    client.get("/api/opportunities?types=Job&q=dev", headers=h)
    assert len(calls) == 1                                          # one ranking for four requests
    client.post("/api/feedback", json={"opportunity_id": 1, "kind": "hide_company"}, headers=h)
    r = client.get("/api/opportunities?page_size=50", headers=h).json()
    assert len(calls) == 2 and r["total"] == 29                     # invalidated, hidden company gone
    client.put("/api/profile", json={"data": {"skills": [{"name": "Python"}]}}, headers=h)
    client.get("/api/opportunities", headers=h)
    assert len(calls) == 3                                          # profile change re-scores


def test_sync_never_embeds_inline_and_marks_changed_for_reembedding(client):
    em.set_embedder(Det())
    try:
        class Src:
            def __init__(self, d): self.d = d
            def collect(self): return [RawJob(external_id="1", title="Dev", company="Acme", url="https://a/1", description=self.d)]
        with SessionLocal() as db:
            s = JobSource(company="Acme", ats="greenhouse", ats_id="acme")
            db.add(s); db.commit()
            sync_source(db, s, Src("python"))
            assert db.query(Opportunity).one().embedding is None      # fetching is not blocked by the model
            assert em.backfill(db) == 1 and db.query(Opportunity).one().embedding
            sync_source(db, s, Src("python"))
            assert db.query(Opportunity).one().embedding is not None  # unchanged listing keeps its vector
            sync_source(db, s, Src("python and SQL now"))
            assert db.query(Opportunity).one().embedding is None      # changed text is re-embedded later
    finally:
        em.set_embedder(None)


def test_nearest_ids_uses_numpy_fallback(client):
    em.set_embedder(Det())
    try:
        with SessionLocal() as db:
            db.add_all([Opportunity(canonical_key=f"n{i}", company="A", title=f"T{i}", type="Job", status="open", skills=[],
                                    embedding=Det().encode([f"t{i}"])[0]) for i in range(5)])
            db.commit()
            target = Det().encode(["t3"])[0]
            ids = em.nearest_ids(db, target, 2)
            assert db.get(Opportunity, ids[0]).title == "T3" and len(ids) == 2
    finally:
        em.set_embedder(None)


def test_every_company_is_reachable_when_only_some_listings_are_embedded(client):
    """Regression: with >3000 listings, retrieval by vector dropped every listing that had no vector yet."""
    em.set_embedder(Det())
    try:
        h = signup(client)
        rng = np.random.default_rng(0)
        sizes = {"Stripe": 900, "Reddit": 300, "Databricks": 700, "SpaceX": 1500, "Cloudflare": 250}
        with SessionLocal() as db:
            for c, n in sizes.items():
                db.bulk_save_objects([Opportunity(canonical_key=f"{c}{i}", company=c, title=f"Software Engineer {i}", type="Job", mode="Remote",
                                                  skills=["Python"], description="python services " * 20, status="open", apply_url="https://x",
                                                  embedding=rng.normal(size=384).tolist() if c in ("Reddit", "SpaceX") else None) for i in range(n)])
            db.commit()
        client.put("/api/profile", json={"data": {"skills": [{"name": "Python"}]}}, headers=h)
        page1 = client.get("/api/opportunities?page_size=50", headers=h).json()
        assert len({i["company"] for i in page1["items"]}) >= 4              # variety on the first page
        got = {i["company"] for i in client.get("/api/opportunities?types=Job&q=software&page_size=50&page=1", headers=h).json()["items"]}
        assert got >= {"Stripe", "Databricks", "Cloudflare"}                  # unembedded companies are present, not hidden
        reachable = {i["company"] for p in range(1, 8) for i in client.get(f"/api/opportunities?page={p}&page_size=50", headers=h).json()["items"]}
        assert reachable == set(sizes)
    finally:
        em.set_embedder(None)


def test_embedded_and_unembedded_listings_score_comparably():
    profile = {"skills": [{"name": "Python", "origin": "stated"}], "projects": []}
    jobs = _jobs(40, lambda i: i < 20)                      # identical text and skills; only the vector differs
    scores = [r["score"] for r in rank_opportunities(profile, {}, jobs, Det())]
    emb, rest = scores[:20], scores[20:]
    assert abs(np.mean(emb) - np.mean(rest)) < 6            # no systematic advantage for either group
