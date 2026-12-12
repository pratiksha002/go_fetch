import logging
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from matching_engine import rank_opportunities

from ..config import settings
from ..models import EmailLog, Opportunity, User, UserPreference, UserProfile
from .embeddings import get_embedder
from .normalize import opp_dict
from .priority import adjusted, home_country

log = logging.getLogger("gofetch.email")


def send_email(to: str, subject: str, html: str) -> None:
    """Resend if a key is configured; otherwise log (development)."""
    if not settings.resend_api_key:
        log.info("[dev email] to=%s subject=%s", to, subject)
        return
    r = httpx.post("https://api.resend.com/emails", timeout=20,
                   headers={"Authorization": f"Bearer {settings.resend_api_key}"},
                   json={"from": settings.email_from, "to": [to], "subject": subject, "html": html})
    r.raise_for_status()


def build_digest(db: Session, user: User, limit: int = 8):
    prof = db.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
    pref = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    p, pr = (prof.data if prof else {}), (pref.data if pref else {})
    sent = {r.opportunity_id for r in db.scalars(select(EmailLog).where(
        EmailLog.user_id == user.id, EmailLog.kind == "daily", EmailLog.status == "sent"))}
    opps = [o for o in db.scalars(select(Opportunity).where(Opportunity.status == "open")) if o.id not in sent
            and (settings.show_sample_data or not o.is_sample)]
    ranked = sorted(zip(opps, rank_opportunities(p, pr, [opp_dict(o, with_vec=True) for o in opps], get_embedder())), key=lambda x: -adjusted(x[1]["score"], x[0].country, home_country(pr)))
    return [(o, m) for o, m in ranked if m["eligibility"]["status"] != "not_eligible"][:limit]


def send_daily_digest(db: Session, user: User) -> dict:
    pref = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    n = ((pref.data if pref else {}).get("notifications") or {})
    if n.get("paused") or n.get("daily") is False:
        return {"sent": 0, "skipped": "notifications paused"}
    items = build_digest(db, user)
    if not items:
        return {"sent": 0, "skipped": "no new matches"}
    rows = []
    for o, _ in items:
        log_row = db.scalar(select(EmailLog).where(EmailLog.user_id == user.id, EmailLog.opportunity_id == o.id, EmailLog.kind == "daily"))
        if not log_row:
            log_row = EmailLog(user_id=user.id, opportunity_id=o.id, kind="daily")
            db.add(log_row)
        rows.append(log_row)
    db.flush()
    body = "".join(f"<li><b>{o.title}</b> at {o.company} ({m['score']}% match, {m['eligibility']['status'].replace('_', ' ')}) "
                   f"<a href='{o.apply_url or settings.app_url}'>Apply</a></li>" for o, m in items)
    html = (f"<p>Hi {user.full_name or 'there'}, here are your top matches for {datetime.now(timezone.utc):%d %b %Y}.</p>"
            f"<ul>{body}</ul><p><a href='{settings.app_url}'>Open your dashboard</a></p>")
    try:
        send_email(user.email, f"{len(items)} new opportunities for you", html)
        for r in rows:
            r.status, r.attempts, r.error = "sent", r.attempts + 1, None
        db.commit()
        return {"sent": len(items)}
    except Exception as exc:
        for r in rows:
            r.status, r.attempts, r.error = "failed", r.attempts + 1, str(exc)[:300]
        db.commit()
        return {"sent": 0, "error": str(exc)[:200]}
