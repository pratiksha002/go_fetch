import threading
import time

from app.database import SessionLocal
from app.models import JobSource
from app.services import embeddings as em
from app.services.sync import sync_source
from app.models import Opportunity
from app.sources.base import RawJob


class SlowEmbedder:
    def encode(self, texts):
        time.sleep(7)          # model inference / first-run load, longer than SQLite's default 5s wait
        return [[0.1] * 8 for _ in texts]


class Fake:
    def collect(self):
        return [RawJob(external_id=str(i), title=f"Dev {i}", company="Acme", url=f"https://a/{i}") for i in range(3)]


def test_register_works_while_background_embedding_runs(client):
    em.set_embedder(SlowEmbedder())
    try:
        with SessionLocal() as db:
            s = JobSource(company="Acme", ats="greenhouse", ats_id="acme")
            db.add(s); db.commit()
        def run():
            with SessionLocal() as db:
                sync_source(db, db.get(JobSource, 1), Fake())
                em.backfill(db)            # the slow model step, run after the fetch like the real cycle
        t = threading.Thread(target=run); t.start()
        time.sleep(1)
        r = client.post("/api/auth/register", json={"email": "a@example.com", "password": "password123", "consent": True})
        t.join()
        assert r.status_code == 201, r.text
    finally:
        em.set_embedder(None)
