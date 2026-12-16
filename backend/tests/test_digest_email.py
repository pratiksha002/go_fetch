import smtplib
from datetime import datetime, timedelta, timezone

import pytest

import app.services.email as em
from app.config import settings
from app.database import SessionLocal
from app.models import DigestRun, EmailLog, Opportunity, User, UserPreference
from .conftest import signup

UTC = timezone.utc


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch):
    for k in ("smtp_host", "smtp_user", "smtp_password", "resend_api_key"):
        monkeypatch.setattr(settings, k, "")
    monkeypatch.setattr(settings, "email_from", "Go Fetch <digest@example.com>")


def make_user(client, email="a@example.com", skills=("Python", "SQL"), **notif):
    h = signup(client, email)
    client.put("/api/profile", json={"data": {"skills": [{"name": s} for s in skills], "country": "India"}}, headers=h)
    if notif:
        client.put("/api/notifications/preferences", json=notif, headers=h)
    return h


def add(db, i=0, **kw):
    base = dict(canonical_key=f"d{i}", company=f"Co{i}", title=f"Data Analyst {i}", type="Internship", mode="Remote", country="India", city="Pune",
                skills=["Python", "SQL"], description="python and sql", status="open", apply_url=f"https://jobs.example/{i}", pay_monthly=30000)
    base.update(kw)
    o = Opportunity(**base)
    db.add(o)
    db.commit()
    return o


class FakeSMTP:
    log = []

    def __init__(self, host, port, timeout=None, context=None):
        FakeSMTP.log.append(("connect", host, port))

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def starttls(self, context=None): FakeSMTP.log.append(("starttls",))
    def login(self, u, p): FakeSMTP.log.append(("login", u, p))
    def send_message(self, msg): FakeSMTP.log.append(("send", msg))


def use_smtp(monkeypatch, port=587):
    FakeSMTP.log = []
    for k, v in (("smtp_host", "smtp.gmail.com"), ("smtp_user", "me@gmail.com"), ("smtp_password", "app-pass-word"), ("smtp_port", port)):
        monkeypatch.setattr(settings, k, v)
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)


# ---------------- delivery ----------------
def test_provider_selection_and_from_address(monkeypatch):
    assert em.email_provider() == "log"
    monkeypatch.setattr(settings, "resend_api_key", "re_123")
    assert em.email_provider() == "resend"
    use_smtp(monkeypatch)
    assert em.email_provider() == "smtp" and em.from_address() == "Go Fetch <me@gmail.com>"      # the account's own address, as Gmail requires


def test_smtp_sends_multipart_over_starttls(monkeypatch):
    use_smtp(monkeypatch)
    em.send_email("you@example.org", "Hello", "<p>Hi</p>", "Hi")
    kinds = [x[0] for x in FakeSMTP.log]
    assert kinds == ["connect", "starttls", "login", "send"] and FakeSMTP.log[0][1:] == ("smtp.gmail.com", 587)
    msg = FakeSMTP.log[-1][1]
    assert msg["To"] == "you@example.org" and msg["Subject"] == "Hello" and msg.get_body(("plain",)).get_content().strip() == "Hi"
    assert "<p>Hi</p>" in msg.get_body(("html",)).get_content()


def test_port_465_uses_ssl_without_starttls(monkeypatch):
    use_smtp(monkeypatch, port=465)
    em.send_email("you@example.org", "Hello", "<p>Hi</p>")
    assert "starttls" not in [x[0] for x in FakeSMTP.log] and FakeSMTP.log[0][2] == 465


def test_delivery_errors_become_friendly_messages(monkeypatch):
    use_smtp(monkeypatch)
    def bad_login(self, u, p): raise smtplib.SMTPAuthenticationError(535, b"bad")
    monkeypatch.setattr(FakeSMTP, "login", bad_login)
    with pytest.raises(em.EmailError, match="App Password"):
        em.send_email("a@b.c", "s", "<p>x</p>")
    def unreachable(*a, **k): raise OSError("timed out")
    monkeypatch.setattr(smtplib, "SMTP", unreachable)
    with pytest.raises(em.EmailError, match="Could not reach the mail server"):
        em.send_email("a@b.c", "s", "<p>x</p>")


# ---------------- content ----------------
def test_digest_lists_new_matches_india_first_and_escapes_everything(client):
    make_user(client)
    with SessionLocal() as db:
        add(db, 1, country="United States", city="Austin", title="Data Analyst US")
        add(db, 2, title="<script>alert(1)</script> Analyst & Co", apply_url="javascript:alert(1)")
        add(db, 3, first_seen=datetime.now(UTC) - timedelta(days=30), title="Old listing")               # not new
        add(db, 4, skills=["Terraform", "Rust", "Kotlin"], description="terraform rust kotlin", title="Unrelated Role")   # below the match threshold
        user = db.query(User).one()
        ranked = em.build_digest(db, user)
        assert [o.title for o, _ in ranked][0].startswith("<script>") and "Old listing" not in [o.title for o, _ in ranked]    # India first
        assert "Unrelated Role" not in [o.title for o, _ in ranked]
        subject, html, text = em.render_digest(user, ranked, len(ranked), datetime.now(UTC), "India")
        assert "<script>" not in html and "&lt;script&gt;" in html and "&amp; Co" in html
        assert "javascript:" not in html and "javascript:" not in text            # unsafe link replaced with the dashboard
        assert subject == "Go Fetch: 2 new opportunities (1 in India)" and "Open your dashboard" in html and "Dashboard:" in text


def test_digest_is_capped_and_says_how_many_were_left_out(client):
    make_user(client, max_items=3)
    with SessionLocal() as db:
        for i in range(8):
            add(db, i)
        user = db.query(User).one()
        res = em.send_daily_digest(db, user)
        assert res["sent"] == 3 and res["total_new"] == 8
        _, html, _ = em.render_digest(user, em.build_digest(db, user)[:3], 8, datetime.now(UTC), "India")
        assert "the top 3 of 8" in html


def test_only_new_since_last_digest_and_nothing_is_emailed_twice(client, monkeypatch):
    make_user(client)
    sent = []
    monkeypatch.setattr(em, "send_email", lambda *a: sent.append(a))
    with SessionLocal() as db:
        add(db, 1)
        user = db.query(User).one()
        assert em.send_daily_digest(db, user)["sent"] == 1
        assert em.send_daily_digest(db, user).get("skipped") == "no new matches" and len(sent) == 1
        add(db, 2)
        assert em.send_daily_digest(db, user)["sent"] == 1 and len(sent) == 2 and "Data Analyst 2" in sent[1][2]


def test_hidden_companies_and_paused_users_get_nothing(client, monkeypatch):
    h = make_user(client)
    monkeypatch.setattr(em, "send_email", lambda *a: None)
    with SessionLocal() as db:
        o = add(db, 1)
        user = db.query(User).one()
    client.post("/api/feedback", json={"opportunity_id": o.id, "kind": "hide_company"}, headers=h)
    with SessionLocal() as db:
        assert em.send_daily_digest(db, db.query(User).one()).get("skipped") == "no new matches"
        add(db, 2)
    client.put("/api/notifications/preferences", json={"paused": True}, headers=h)
    with SessionLocal() as db:
        assert em.send_daily_digest(db, db.query(User).one()).get("skipped") == "notifications paused"


# ---------------- schedule ----------------
def at(h, m=0, day=14):                      # a UTC moment
    return datetime(2026, 12, day, h, m, tzinfo=UTC)


def test_digest_goes_out_once_a_day_at_the_users_local_hour(client, monkeypatch):
    make_user(client, hour=8, timezone="Asia/Kolkata")        # 08:00 IST = 02:30 UTC
    sent = []
    monkeypatch.setattr(em, "send_email", lambda *a: sent.append(a))
    with SessionLocal() as db:
        add(db, 1)
        assert em.send_due_digests(db, at(2, 29)) == [] and not sent                      # 07:59 in India: too early
        r = em.send_due_digests(db, at(2, 31))
        assert len(r) == 1 and r[0]["sent"] == 1 and len(sent) == 1
        assert em.send_due_digests(db, at(9)) == [] and em.send_due_digests(db, at(15)) == []   # already sent today
        add(db, 2, first_seen=at(20))                                                           # discovered later on the 14th
        assert em.send_due_digests(db, at(2, 31, day=15))[0]["sent"] == 1                     # next local day: the new listing
        run = db.query(DigestRun).order_by(DigestRun.id.desc()).first()
        assert run.status == "sent" and run.items == 1 and run.local_date == "2026-12-15"


def test_a_day_with_nothing_new_is_recorded_so_it_is_not_rechecked(client, monkeypatch):
    make_user(client, hour=0)
    monkeypatch.setattr(em, "send_email", lambda *a: None)
    with SessionLocal() as db:
        assert em.send_due_digests(db, at(10))[0]["skipped"] == "no new matches"
        assert em.send_due_digests(db, at(11)) == [] and db.query(DigestRun).one().status == "skipped"


def test_failed_sends_retry_after_30_minutes_up_to_three_times(client, monkeypatch):
    make_user(client, hour=0)
    calls = []
    def boom(*a):
        calls.append(1)
        raise em.EmailError("mail server down")
    monkeypatch.setattr(em, "send_email", boom)
    with SessionLocal() as db:
        add(db, 1)
        assert em.send_due_digests(db, at(10, 0))[0]["error"] == "mail server down"
        assert em.send_due_digests(db, at(10, 10)) == []                                  # too soon
        assert len(em.send_due_digests(db, at(10, 31))) == 1                              # retry 2
        assert len(em.send_due_digests(db, at(11, 5))) == 1                               # retry 3
        assert em.send_due_digests(db, at(12, 0)) == [] and len(calls) == 3               # gives up for the day
        monkeypatch.setattr(em, "send_email", lambda *a: None)
        assert em.send_due_digests(db, at(10, 0, day=15))[0]["sent"] == 1                 # tomorrow starts fresh


def test_a_second_process_cannot_send_the_same_digest(client, monkeypatch):
    make_user(client, hour=0)
    sent = []
    monkeypatch.setattr(em, "send_email", lambda *a: sent.append(1))
    with SessionLocal() as db:
        add(db, 1)
        u = db.query(User).one()
        db.add(DigestRun(user_id=u.id, local_date="2026-12-14", status="sending", updated_at=at(9, 59)))   # another worker is mid-send
        db.commit()
        assert em.send_due_digests(db, at(10, 0)) == [] and not sent
        assert len(em.send_due_digests(db, at(10, 20))) == 1                               # that worker crashed: picked up after 15 minutes


def test_scheduler_survives_one_users_crash(client, monkeypatch):
    make_user(client, "a@example.com", hour=0)
    make_user(client, "b@example.com", hour=0)
    sent = []
    def flaky(to, *a):
        if to == "a@example.com":
            raise RuntimeError("boom")
        sent.append(to)
    monkeypatch.setattr(em, "send_email", flaky)
    with SessionLocal() as db:
        add(db, 1)
        res = {r["user"]: r for r in em.send_due_digests(db, at(10))}
        assert "boom" in res["a@example.com"]["error"] and sent == ["b@example.com"]


# ---------------- endpoints ----------------
def test_status_test_email_and_manual_digest_endpoints(client, monkeypatch):
    h = make_user(client)
    st = client.get("/api/notifications/status", headers=h).json()
    assert st["provider"] == "log" and st["delivers"] is False
    t = client.post("/api/notifications/test", headers=h).json()
    assert t["ok"] is False and "SMTP_HOST" in t["error"]                                # clear next step, not a silent success
    with SessionLocal() as db:
        add(db, 1)
    r = client.post("/api/notifications/send-digest", headers=h).json()
    assert r["sent"] == 1 and "only written to the server log" in r["note"]
    use_smtp(monkeypatch)
    assert client.get("/api/notifications/status", headers=h).json()["provider"] == "smtp"
    assert client.post("/api/notifications/test", headers=h).json() == {"ok": True, "provider": "smtp", "to": "a@example.com"}
    again = client.post("/api/notifications/send-digest", headers=h).json()
    assert again["sent"] == 1 and again["delivered"] is True                             # a sample can be requested repeatedly
    with SessionLocal() as db:
        assert db.query(EmailLog).count() == 0                                           # and does not use up tomorrow's listings
    assert client.get("/api/health").json()["config"]["email_delivery"] == "smtp"


def test_notification_settings_validate_and_persist(client):
    h = make_user(client)
    assert client.put("/api/notifications/preferences", json={"timezone": "Mars/Base"}, headers=h).status_code == 422
    assert client.put("/api/notifications/preferences", json={"hour": 25}, headers=h).status_code == 422
    r = client.put("/api/notifications/preferences", json={"hour": 7, "timezone": "America/New_York", "max_items": 10, "min_score": 50}, headers=h).json()["notifications"]
    assert r["max_items"] == 10 and r["min_score"] == 50 and r["timezone"] == "America/New_York"
    with SessionLocal() as db:
        u = db.query(User).one()
        assert em._notif(db, u)["hour"] == 7
