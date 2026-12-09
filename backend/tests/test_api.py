import io

import docx

from app.database import SessionLocal
from app.models import Opportunity
from .conftest import signup


def add_opp(**kw):
    base = dict(canonical_key=f"k{kw.get('title')}", company="Acme", title="Dev", type="Internship", mode="Remote",
                description="python work", skills=["Python"], status="open", apply_url="https://x.test/1")
    base.update(kw)
    with SessionLocal() as db:
        o = Opportunity(**base)
        db.add(o)
        db.commit()
        return o.id


def test_auth_required_and_consent(client):
    assert client.get("/api/opportunities").status_code == 401
    r = client.post("/api/auth/register", json={"email": "a@example.com", "password": "password123", "consent": False})
    assert r.status_code == 422


def test_users_are_isolated(client):
    a, b = signup(client, "a@example.com"), signup(client, "b@example.com")
    client.put("/api/profile", json={"data": {"degree": "B.Sc"}}, headers=a)
    assert client.get("/api/profile", headers=b).json()["profile"] == {}
    f = client.post("/api/profile/documents", files={"file": ("cv.docx", _docx("Python"), "application/octet-stream")}, headers=a)
    assert client.get(f"/api/profile/documents/{f.json()['id']}", headers=b).status_code == 404


def _docx(text):
    d, buf = docx.Document(), io.BytesIO()
    for line in text.split("\n"):
        d.add_paragraph(line)
    d.save(buf)
    return buf.getvalue()


def test_upload_validation_and_analyze(client):
    h = signup(client)
    assert client.post("/api/profile/documents", files={"file": ("x.exe", b"MZ", "a/b")}, headers=h).status_code == 422
    assert client.post("/api/profile/documents", files={"file": ("x.pdf", b"not a pdf", "a/b")}, headers=h).status_code == 422
    cv = "Asha\nB.Sc Data Science, expected graduation 2027\nSkills\nPython, FastAPI, SQL, sklearn\nProjects\nChurn Predictor\n- Built with Python and FastAPI"
    client.post("/api/profile/documents", files={"file": ("cv.docx", _docx(cv), "a/b")}, headers=h)
    p = client.post("/api/profile/analyze", headers=h).json()["profile"]
    names = {s["name"] for s in p["skills"]}
    assert {"Python", "FastAPI", "SQL", "scikit-learn"} <= names
    assert p["grad_year"] == 2027 and p["degree"] == "B.Sc" and p["projects"][0]["tech"]


def test_filters_save_track_feedback(client):
    h = signup(client)
    a = add_opp(title="Py Intern", skills=["Python"])
    b = add_opp(title="Java Job", type="Job", mode="On-site", skills=["Java"], company="Beta", pay_monthly=90000)
    r = client.get("/api/opportunities?types=Job", headers=h).json()
    assert [i["id"] for i in r["items"]] == [b]
    assert client.get("/api/opportunities?skills=Python", headers=h).json()["total"] == 1
    assert client.get("/api/opportunities?min_pay=50000", headers=h).json()["total"] == 1
    client.post("/api/saved-jobs", json={"opportunity_id": a}, headers=h)
    assert client.get("/api/saved-jobs", headers=h).json()["items"][0]["saved"] is True
    client.delete(f"/api/saved-jobs/{a}", headers=h)
    assert client.get("/api/saved-jobs", headers=h).json()["items"] == []
    assert client.post("/api/applications", json={"opportunity_id": a, "status": "applied"}, headers=h).status_code == 201
    assert client.post("/api/applications", json={"opportunity_id": a, "status": "bogus"}, headers=h).status_code == 422
    client.post("/api/feedback", json={"opportunity_id": b, "kind": "hide_company"}, headers=h)
    assert client.get("/api/opportunities", headers=h).json()["total"] == 1


def test_admin_only(client):
    h = signup(client)
    assert client.get("/api/admin/sources", headers=h).status_code == 403
    adm = signup(client, "admin@example.com")
    assert client.post("/api/admin/sources", json={"company": "X", "ats": "lever", "ats_id": "x"}, headers=adm).status_code == 201
