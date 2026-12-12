import hashlib
import json
import time
from collections import OrderedDict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from matching_engine import rank_opportunities

from ..config import settings
from ..database import get_db
from ..models import Application, Opportunity, SavedJob, User, UserFeedback, UserPreference, UserProfile
from ..security import current_user
from ..services.email import send_daily_digest
from ..services.embeddings import get_embedder, nearest_ids
from ..services.normalize import opp_dict
from ..services.priority import adjusted, home_country

router = APIRouter(prefix="/api", tags=["opportunities"])
STATUSES = ["saved", "interested", "applied", "interviewing", "offered", "rejected", "withdrawn"]


def _ctx(db, user):
    pr = db.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
    pf = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    return (pr.data if pr else {}), (pf.data if pf else {})


def _base_query(db, user):
    q = select(Opportunity).where(Opportunity.status == "open")
    if not settings.show_sample_data:
        q = q.where(Opportunity.is_sample.is_(False))
    hidden = [c for c in db.scalars(select(UserFeedback.company).where(
        UserFeedback.user_id == user.id, UserFeedback.kind == "hide_company")) if c]
    irrelevant = list(db.scalars(select(UserFeedback.opportunity_id).where(
        UserFeedback.user_id == user.id, UserFeedback.kind == "irrelevant")))
    if hidden:
        q = q.where(Opportunity.company.notin_(hidden))
    if irrelevant:
        q = q.where(Opportunity.id.notin_([i for i in irrelevant if i]))
    return q


def _decorate(rows, profile, prefs, saved):
    dicts = [opp_dict(o, with_vec=True) for o in rows]
    for d, m in zip(dicts, rank_opportunities(profile, prefs, dicts, get_embedder())):
        d["match"], d["saved"] = m, d["id"] in saved
        d.pop("embedding", None)          # never send vectors to the browser
    return dicts


_CACHE: "OrderedDict[int, tuple[float, str, list[dict]]]" = OrderedDict()
CACHE_TTL, CACHE_USERS, MAX_SCORED = 120, 20, 3000


def invalidate(user_id: int):
    _CACHE.pop(user_id, None)


def _scored(db: Session, user: User) -> list[dict]:
    """Every visible open listing scored for this user. Cached briefly: filtering, sorting and paging then cost
    nothing, and the heavy work (embeddings + ranking) runs once per profile/preferences/data change."""
    profile, prefs = _ctx(db, user)
    fb = db.scalar(select(func.count()).select_from(UserFeedback).where(UserFeedback.user_id == user.id))
    n, last = db.execute(select(func.count(), func.max(Opportunity.last_verified)).where(Opportunity.status == "open")).one()
    key = hashlib.md5(json.dumps([profile, prefs, fb, n, str(last)], sort_keys=True, default=str).encode()).hexdigest()
    hit = _CACHE.get(user.id)
    if hit and hit[1] == key and time.time() - hit[0] < CACHE_TTL:
        _CACHE.move_to_end(user.id)
        return hit[2]
    stmt, e = _base_query(db, user), get_embedder()
    if e and profile.get("skills") and n > MAX_SCORED:        # candidate retrieval: pgvector HNSW on Postgres
        ptxt = " ".join(s["name"] for s in profile["skills"]) + " " + " ".join(prefs.get("roles") or [])
        keep = set(nearest_ids(db, e.encode([ptxt])[0], MAX_SCORED))
        keep |= set(db.scalars(select(Opportunity.id).where(          # not embedded yet: never hide them
            Opportunity.status == "open", Opportunity.embedding.is_(None)).order_by(Opportunity.id.desc()).limit(MAX_SCORED)))
        stmt = stmt.where(Opportunity.id.in_(keep))
    items = _decorate(db.scalars(stmt).all(), profile, prefs, set())
    for d in items:
        d["description"] = (d["description"] or "")[:1200]    # keep the cache small; the detail view loads the full text
    _CACHE[user.id] = (time.time(), key, items)
    while len(_CACHE) > CACHE_USERS:
        _CACHE.popitem(last=False)
    return items


def _diversify(items: list[dict], home: str) -> list[dict]:
    """Ordering only: listings in the user's home country get a bonus, and each extra listing from the same company
    loses 1.5 points of rank, so one employer with hundreds of similar roles can't fill the whole page.
    The score shown to the user is unchanged."""
    seen: dict[str, int] = {}
    ranked = []
    for d in sorted(items, key=lambda d: -adjusted(d["match"]["score"], d["country"], home)):
        k = seen.get(d["company"], 0)
        seen[d["company"]] = k + 1
        ranked.append((adjusted(d["match"]["score"], d["country"], home) - 1.5 * k, d))
    ranked.sort(key=lambda t: -t[0])
    return [d for _, d in ranked]


@router.get("/opportunities")
def list_opportunities(q: str = "", types: list[str] = Query([]), modes: list[str] = Query([]),
                       skills: list[str] = Query([]), countries: list[str] = Query([]), min_pay: int = 0,
                       sort: str = "match", page: int = 1, page_size: int = Query(12, le=50),
                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    needle = q.lower().strip()

    def keep(d):
        return ((not types or d["type"] in types) and (not modes or d["mode"] in modes)
                and (not countries or d["country"] in countries)
                and (not min_pay or (d["pay_monthly"] or 0) >= min_pay)       # unknown pay never passes a minimum
                and all(s in d["skills"] for s in skills)
                and (not needle or needle in f"{d['title']} {d['company']} {d['description']} {' '.join(d['skills'])}".lower()))
    saved = set(db.scalars(select(SavedJob.opportunity_id).where(SavedJob.user_id == user.id)))
    items = [{**d, "saved": d["id"] in saved} for d in _scored(db, user) if keep(d)]
    key = {"match": lambda d: -d["match"]["score"],
           "new": lambda d: -(datetime.fromisoformat(d["first_seen"]).timestamp() if d["first_seen"] else 0),
           "deadline": lambda d: d["deadline"] or "9999",
           "pay": lambda d: -(d["pay_monthly"] or 0)}.get(sort, lambda d: -d["match"]["score"])
    items.sort(key=key)
    home = home_country(_ctx(db, user)[1])
    if sort == "match":
        items = _diversify(items, home)
    total, start = len(items), (max(page, 1) - 1) * page_size
    return {"items": items[start:start + page_size], "total": total, "page": page, "priority_country": home if sort == "match" else ""}


@router.get("/opportunities/facets")
def facets(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Opportunity.country, func.count()).where(Opportunity.status == "open").group_by(Opportunity.country)).all()
    return {"countries": [c for c, _ in sorted(rows, key=lambda r: -r[1]) if c]}


@router.get("/opportunities/{oid}")
def get_opportunity(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o = db.get(Opportunity, oid)
    if not o:
        raise HTTPException(404, "Opportunity not found.")
    profile, prefs = _ctx(db, user)
    saved = set(db.scalars(select(SavedJob.opportunity_id).where(SavedJob.user_id == user.id)))
    return _decorate([o], profile, prefs, saved)[0]


@router.get("/recommendations")
def recommendations(limit: int = Query(20, le=50), user: User = Depends(current_user), db: Session = Depends(get_db)):
    profile, prefs = _ctx(db, user)
    home = home_country(prefs)
    saved = set(db.scalars(select(SavedJob.opportunity_id).where(SavedJob.user_id == user.id)))
    items = [{**d, "saved": d["id"] in saved} for d in _scored(db, user) if d["match"]["eligibility"]["status"] != "not_eligible"]
    items.sort(key=lambda d: -adjusted(d["match"]["score"], d["country"], home))
    return {"items": items[:limit], "profile_complete": bool(profile.get("skills"))}


class OppRef(BaseModel):
    opportunity_id: int


@router.post("/saved-jobs", status_code=201)
def save(body: OppRef, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not db.get(Opportunity, body.opportunity_id):
        raise HTTPException(404, "Opportunity not found.")
    if not db.scalar(select(SavedJob).where(SavedJob.user_id == user.id, SavedJob.opportunity_id == body.opportunity_id)):
        db.add(SavedJob(user_id=user.id, opportunity_id=body.opportunity_id))
        db.commit()
    return {"saved": True}


@router.delete("/saved-jobs/{oid}", status_code=204)
def unsave(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(SavedJob).where(SavedJob.user_id == user.id, SavedJob.opportunity_id == oid))
    if row:
        db.delete(row)
        db.commit()


@router.get("/saved-jobs")
def saved_list(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = list(db.scalars(select(SavedJob.opportunity_id).where(SavedJob.user_id == user.id)))
    rows = db.scalars(select(Opportunity).where(Opportunity.id.in_(ids))).all() if ids else []
    profile, prefs = _ctx(db, user)
    return {"items": _decorate(rows, profile, prefs, set(ids))}


class AppIn(BaseModel):
    opportunity_id: int
    status: str = "saved"


@router.post("/applications", status_code=201)
def track(body: AppIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.status not in STATUSES:
        raise HTTPException(422, f"Status must be one of: {', '.join(STATUSES)}.")
    if not db.get(Opportunity, body.opportunity_id):
        raise HTTPException(404, "Opportunity not found.")
    a = db.scalar(select(Application).where(Application.user_id == user.id, Application.opportunity_id == body.opportunity_id))
    if a:
        a.status = body.status
    else:
        db.add(Application(user_id=user.id, opportunity_id=body.opportunity_id, status=body.status))
    db.commit()
    return {"status": body.status}


@router.get("/applications")
def applications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Application, Opportunity).join(Opportunity).where(Application.user_id == user.id)).all()
    return {"items": [{"status": a.status, "updated_at": a.updated_at.isoformat(),
                       "opportunity": opp_dict(o)} for a, o in rows], "statuses": STATUSES}


class FeedbackIn(BaseModel):
    opportunity_id: int
    kind: str


@router.post("/feedback", status_code=201)
def feedback(body: FeedbackIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.kind not in {"relevant", "irrelevant", "hide_company", "wrong_eligibility"}:
        raise HTTPException(422, "Unknown feedback type.")
    o = db.get(Opportunity, body.opportunity_id)
    if not o:
        raise HTTPException(404, "Opportunity not found.")
    db.add(UserFeedback(user_id=user.id, opportunity_id=o.id, kind=body.kind,
                        company=o.company if body.kind == "hide_company" else None))
    db.commit()   # stored per user; never feeds a global model automatically
    invalidate(user.id)
    return {"ok": True}


class NotifIn(BaseModel):
    daily: bool = True
    paused: bool = False
    hour: int = 8
    timezone: str = "Asia/Kolkata"


@router.put("/notifications/preferences")
def notif_prefs(body: NotifIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    if not r:
        r = UserPreference(user_id=user.id, data={})
        db.add(r)
    r.data = {**(r.data or {}), "notifications": body.model_dump()}
    db.commit()
    return {"notifications": r.data["notifications"]}


@router.post("/notifications/send-digest")
def digest_now(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return send_daily_digest(db, user)
