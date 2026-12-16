"""Email delivery and the digest of new job listings."""
import html as _html
import logging
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from matching_engine import rank_opportunities

from ..config import settings
from ..models import DigestRun, EmailLog, Opportunity, User, UserPreference, UserProfile
from .embeddings import get_embedder
from .normalize import opp_dict
from .priority import adjusted, home_country
from .visibility import visible_query

log = logging.getLogger("gofetch.email")
RETRY_GAP = timedelta(minutes=30)
STUCK_AFTER = timedelta(minutes=15)
MAX_ATTEMPTS = 3


class EmailError(Exception):
    """A delivery problem with a message that is safe and useful to show the user."""


# ---------------------------------------------------------------- delivery
def email_provider() -> str:
    if settings.smtp_host and settings.smtp_user and settings.smtp_password:
        return "smtp"
    return "resend" if settings.resend_api_key else "log"


def from_address() -> str:
    if "example.com" in settings.email_from and settings.smtp_user:    # Gmail and most hosts only accept the account's own address
        return f"Go Fetch <{settings.smtp_user}>"
    return settings.email_from


def _send_smtp(to: str, subject: str, html: str, text: str) -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = from_address(), to, subject
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    ctx = ssl.create_default_context()
    try:
        if settings.smtp_port == 465:
            server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=30, context=ctx)
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30)
        with server:
            if settings.smtp_port != 465 and settings.smtp_starttls:
                server.starttls(context=ctx)
            server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise EmailError("The mail server rejected the login. Check SMTP_USER and SMTP_PASSWORD (Gmail needs an App Password, not your normal password).")
    except smtplib.SMTPRecipientsRefused:
        raise EmailError(f"The mail server refused the address {to}.")
    except (smtplib.SMTPException, OSError) as exc:
        raise EmailError(f"Could not reach the mail server {settings.smtp_host}:{settings.smtp_port} ({type(exc).__name__}). Check SMTP_HOST, SMTP_PORT and your internet connection.")


def _send_resend(to: str, subject: str, html: str, text: str) -> None:
    try:
        r = httpx.post("https://api.resend.com/emails", timeout=20, headers={"Authorization": f"Bearer {settings.resend_api_key}"},
                       json={"from": from_address(), "to": [to], "subject": subject, "html": html, "text": text})
        r.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise EmailError(f"Resend rejected the email (HTTP {exc.response.status_code}). Check RESEND_API_KEY and that EMAIL_FROM uses a domain verified in Resend.")
    except httpx.HTTPError as exc:
        raise EmailError(f"Could not reach Resend ({type(exc).__name__}).")


def send_email(to: str, subject: str, html: str, text: str = "") -> None:
    """Sends through SMTP or Resend; with neither configured it only logs (development). Raises EmailError on failure."""
    provider = email_provider()
    if provider == "smtp":
        _send_smtp(to, subject, html, text or subject)
    elif provider == "resend":
        _send_resend(to, subject, html, text or subject)
    else:
        log.info("[dev email, not delivered] to=%s subject=%s", to, subject)


# ---------------------------------------------------------------- content
def _safe_url(u: str | None) -> str | None:
    return u if u and u.lower().startswith(("http://", "https://")) else None


def _pay(o: Opportunity) -> str:
    return "" if o.pay_monthly is None else f"₹{o.pay_monthly // 1000}K/mo"


def _meta(o: Opportunity) -> str:
    where = ", ".join(x for x in (o.city, o.country) if x) or "Location not listed"
    return " · ".join(x for x in (o.company, f"{o.mode + ' · ' if o.mode else ''}{where}", o.type, _pay(o)) if x)


def render_digest(user: User, items: list[tuple[Opportunity, dict]], total: int, since: datetime, home: str) -> tuple[str, str, str]:
    """(subject, html, text). Every value that came from a job board is escaped; only http(s) links are kept."""
    e = _html.escape
    n_home = sum(1 for o, _ in items if home and (o.country or "").lower() == home.lower())
    subject = f"Go Fetch: {total} new {'opportunity' if total == 1 else 'opportunities'}" + (f" ({n_home} in {home})" if n_home else "")
    name = (user.full_name or "").split(" ")[0] or "there"
    shown = f"the top {len(items)} of {total}" if total > len(items) else f"all {total}"
    dash = settings.app_url.rstrip("/")
    cards, lines = [], [f"Hi {name}, here are {shown} new listings since {since:%d %b} that match you.", ""]
    for o, m in items:
        link = _safe_url(o.apply_url) or dash
        reason = (m.get("explanation") or "").split(". ")[0].rstrip(".")
        cards.append(
            f'<tr><td style="padding:14px 0;border-bottom:1px solid #d9e2ef">'
            f'<div style="font-size:16px;font-weight:700"><a href="{e(link)}" style="color:#4c1fd1;text-decoration:none">{e(o.title)}</a>'
            f' <span style="background:#ffd23f;color:#0a0a12;border-radius:6px;padding:1px 7px;font-size:12px;font-weight:700">{m["score"]}% match</span></div>'
            f'<div style="color:#4a4a63;font-size:13px;margin:3px 0">{e(_meta(o))}</div>'
            f'<div style="font-size:13px;margin-top:4px">{e(reason)}</div></td></tr>')
        lines += [f"{o.title} ({m['score']}% match)", f"  {_meta(o)}", f"  {link}", ""]
    html = (f'<div style="font-family:Segoe UI,Arial,sans-serif;max-width:640px;margin:auto;color:#0a0a12">'
            f'<h2 style="margin:0 0 6px">Your new job listings</h2><p style="margin:0 0 10px">Hi {e(name)}, here are {e(shown)} new listings since {since:%d %b} that match you.</p>'
            f'<table width="100%" cellpadding="0" cellspacing="0">{"".join(cards)}</table>'
            f'<p style="margin-top:18px"><a href="{e(dash)}" style="color:#4c1fd1">Open your dashboard</a> · '
            f'<a href="{e(dash)}/#/settings" style="color:#4c1fd1">Change email settings</a></p></div>')
    lines += [f"Dashboard: {dash}", f"Email settings: {dash}/#/settings"]
    return subject, html, "\n".join(lines)


# ---------------------------------------------------------------- selection
def _notif(db: Session, user: User) -> dict:
    pref = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    return {"daily": True, "paused": False, "hour": 8, "timezone": "Asia/Kolkata", **((pref.data if pref else {}).get("notifications") or {})}


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def last_sent_at(db: Session, user: User) -> datetime | None:
    return _aware(db.scalar(select(DigestRun.sent_at).where(DigestRun.user_id == user.id, DigestRun.status == "sent").order_by(DigestRun.id.desc()).limit(1)))


def candidates(db: Session, user: User, since: datetime, exclude_sent: bool = True):
    """Every new, eligible listing for this user, best first (home country first), after their minimum-match setting."""
    prof = db.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
    pref = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    p, pr = (prof.data if prof else {}), (pref.data if pref else {})
    n = _notif(db, user)
    stmt = visible_query(db, user).where(Opportunity.first_seen > since)
    if exclude_sent:
        sent = select(EmailLog.opportunity_id).where(EmailLog.user_id == user.id, EmailLog.kind == "daily", EmailLog.status == "sent")
        stmt = stmt.where(Opportunity.id.not_in(sent))
    opps = list(db.scalars(stmt))
    if not opps:
        return [], pr
    ranked = list(zip(opps, rank_opportunities(p, pr, [opp_dict(o, with_vec=True) for o in opps], get_embedder())))
    ranked = [(o, m) for o, m in ranked if m["eligibility"]["status"] != "not_eligible"]
    if p.get("skills"):                      # without a profile there is nothing to judge a match by, so no threshold
        ranked = [(o, m) for o, m in ranked if m["score"] >= int(n.get("min_score", settings.digest_min_score))]
    home = home_country(pr)
    ranked.sort(key=lambda x: -adjusted(x[1]["score"], x[0].country, home))
    return ranked, pr


def build_digest(db: Session, user: User, limit: int | None = None, since: datetime | None = None):
    since = since or last_sent_at(db, user) or datetime.now(timezone.utc) - timedelta(days=settings.digest_first_lookback_days)
    ranked, _ = candidates(db, user, since)
    return ranked[: limit or int(_notif(db, user).get("max_items", settings.digest_max_items))]


def send_daily_digest(db: Session, user: User, manual: bool = False) -> dict:
    """Sends the digest of new listings. manual=True is the Settings button: it looks back a full week, ignores the
    pause switch and does not count the listings as 'already emailed', so the real digest is unaffected."""
    n = _notif(db, user)
    if not manual and (n.get("paused") or n.get("daily") is False):
        return {"sent": 0, "skipped": "notifications paused"}
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=settings.digest_first_lookback_days) if manual else (last_sent_at(db, user) or now - timedelta(days=settings.digest_first_lookback_days))
    ranked, pr = candidates(db, user, since, exclude_sent=not manual)
    cap = int(n.get("max_items", settings.digest_max_items))
    items = ranked[:cap]
    base = {"provider": email_provider(), "to": user.email}
    if not items:
        return {**base, "sent": 0, "skipped": "no new matches"}
    rows = []
    if not manual:
        for o, _ in items:
            row = db.scalar(select(EmailLog).where(EmailLog.user_id == user.id, EmailLog.opportunity_id == o.id, EmailLog.kind == "daily"))
            if not row:
                row = EmailLog(user_id=user.id, opportunity_id=o.id, kind="daily")
                db.add(row)
            rows.append(row)
        db.flush()
    subject, html, text = render_digest(user, items, len(ranked), since, home_country(pr))
    try:
        send_email(user.email, subject, html, text)
    except Exception as exc:                      # EmailError has a friendly message; anything unexpected is shown with its type
        msg = str(exc) if isinstance(exc, EmailError) else f"{type(exc).__name__}: {exc}"
        for r in rows:
            r.status, r.attempts, r.error = "failed", r.attempts + 1, msg[:300]
        db.commit()
        return {**base, "sent": 0, "error": msg}
    for r in rows:
        r.status, r.attempts, r.error = "sent", r.attempts + 1, None
    db.commit()
    return {**base, "sent": len(items), "total_new": len(ranked), "delivered": base["provider"] != "log"}


# ---------------------------------------------------------------- schedule
def _tz(name: str):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return timezone(timedelta(hours=5, minutes=30)) if name == "Asia/Kolkata" else timezone.utc


def valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return name == "Asia/Kolkata"


def send_due_digests(db: Session, now: datetime | None = None) -> list[dict]:
    """Once per user per local day, at or after their chosen hour. The (user, date) row is claimed before sending,
    so two processes can never both send; a failed send is retried (30 minutes apart, 3 times)."""
    now = now or datetime.now(timezone.utc)
    out = []
    for user in db.scalars(select(User).where(User.verified.is_(True))).all():
        n = _notif(db, user)
        if n.get("paused") or n.get("daily") is False:
            continue
        local = now.astimezone(_tz(n["timezone"]))
        if local.hour < int(n["hour"]):
            continue
        today = local.date().isoformat()
        run = db.scalar(select(DigestRun).where(DigestRun.user_id == user.id, DigestRun.local_date == today))
        if run:
            age = now - _aware(run.updated_at)
            retry = (run.status == "failed" and run.attempts < MAX_ATTEMPTS and age >= RETRY_GAP) or (run.status == "sending" and age >= STUCK_AFTER)
            if not retry:
                continue
            run.status, run.attempts, run.updated_at = "sending", run.attempts + 1, now
            db.commit()
        else:
            run = DigestRun(user_id=user.id, local_date=today, status="sending", attempts=1, updated_at=now)
            db.add(run)
            try:
                db.commit()
            except IntegrityError:               # another process claimed today's digest first
                db.rollback()
                continue
        try:
            res = send_daily_digest(db, user)
        except Exception as exc:                 # one user's problem must not stop the others
            log.exception("digest for %s crashed", user.email)
            res = {"sent": 0, "error": f"{type(exc).__name__}: {exc}"}
        run = db.get(DigestRun, run.id)
        if res.get("error"):
            run.status, run.error = "failed", res["error"][:500]
        else:
            run.status, run.error, run.items = ("sent" if res.get("sent") else "skipped"), None, res.get("sent", 0)
            run.sent_at = now if res.get("sent") else None
        run.updated_at = now
        db.commit()
        out.append({"user": user.email, "date": today, **{k: v for k, v in res.items() if k in ("sent", "skipped", "error", "provider")}})
    return out
