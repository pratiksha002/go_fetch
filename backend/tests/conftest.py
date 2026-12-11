import os
import tempfile

_d = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_d}/test.db"
os.environ["UPLOAD_DIR"] = f"{_d}/uploads"
os.environ["ADMIN_EMAILS"] = "admin@example.com"
os.environ["AUTO_SYNC"] = "false"
os.environ["EMBEDDINGS_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient

from app.database import Base, engine
from app.main import app
from app.security import _hits


@pytest.fixture()
def client():
    _hits.clear()
    from app.api import opportunities
    opportunities._CACHE.clear()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    return TestClient(app)


def signup(client, email="a@example.com"):
    r = client.post("/api/auth/register", json={"email": email, "password": "password123", "full_name": "Test", "consent": True})
    assert r.status_code == 201, r.text
    t = client.post("/api/auth/login", json={"email": email, "password": "password123"}).json()["token"]
    return {"Authorization": f"Bearer {t}"}
