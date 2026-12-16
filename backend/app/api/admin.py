from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import JobSource, SyncRun
from ..security import admin_user
from ..services.scheduler import run_source
from ..services.sync import sync_due
from ..sources import REGISTRY

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(admin_user)])


class SourceIn(BaseModel):
    company: str
    ats: str                      # provider key, see GET /api/admin/providers
    ats_id: str
    website: str | None = None
    career_url: str | None = None
    frequency_hours: int = Field(24, ge=1, le=24 * 14)
    config: dict | None = None


class SourcePatch(BaseModel):
    enabled: bool | None = None
    frequency_hours: int | None = Field(None, ge=1, le=24 * 14)
    config: dict | None = None


def _row(s: JobSource) -> dict:
    return {"id": s.id, "company": s.company, "provider": s.provider or s.ats, "ats_id": s.ats_id, "enabled": s.enabled,
            "approval": s.approval, "discovered_from": s.discovered_from, "health": s.health, "frequency_hours": s.frequency_hours, "last_success": s.last_success,
            "next_sync": s.next_sync, "consecutive_failures": s.consecutive_failures, "last_error": s.last_error}


@router.get("/providers")
def providers():
    return {"items": [{"provider": k, "source_type": v.source_type, "doc": (v.__doc__ or "").strip().split("\n")[0]}
                      for k, v in sorted(REGISTRY.items())]}


@router.get("/sources")
def sources(approval: str | None = None, db: Session = Depends(get_db)):
    q = select(JobSource).order_by(JobSource.company)
    if approval:
        q = q.where(JobSource.approval == approval)
    return {"items": [_row(s) for s in db.scalars(q)]}


class ScanIn(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=20)
    company: str | None = None


@router.post("/discovery/run")
def discovery_run(db: Session = Depends(get_db)):
    """Looks for new boards in the apply links we already store."""
    from ..services.discovery import discover_from_listings
    return discover_from_listings(db)


@router.post("/discovery/scan")
def discovery_scan(body: ScanIn, db: Session = Depends(get_db)):
    """Scans company careers pages (robots.txt respected) for links to supported boards."""
    from ..services.discovery import discover_from_pages
    return discover_from_pages(db, body.urls, body.company)


@router.post("/sources/{sid}/approve")
def approve(sid: int, db: Session = Depends(get_db)):
    s = db.get(JobSource, sid)
    if not s:
        raise HTTPException(404, "Source not found.")
    s.approval, s.enabled, s.next_sync = "approved", True, None
    db.commit()
    return _row(s)


@router.post("/sources/{sid}/reject")
def reject(sid: int, db: Session = Depends(get_db)):
    s = db.get(JobSource, sid)
    if not s:
        raise HTTPException(404, "Source not found.")
    s.approval, s.enabled = "rejected", False
    db.commit()
    return _row(s)


@router.post("/sources", status_code=201)
def add_source(body: SourceIn, db: Session = Depends(get_db)):
    if body.ats not in REGISTRY:
        raise HTTPException(422, f"Provider must be one of: {', '.join(sorted(REGISTRY))}.")
    if db.scalar(select(JobSource).where(JobSource.ats == body.ats, JobSource.ats_id == body.ats_id)):
        raise HTTPException(409, "This source is already registered.")
    s = JobSource(**body.model_dump(), provider=body.ats)
    db.add(s)
    db.commit()
    return {"id": s.id}


@router.patch("/sources/{sid}")
def patch_source(sid: int, body: SourcePatch, db: Session = Depends(get_db)):
    s = db.get(JobSource, sid)
    if not s:
        raise HTTPException(404, "Source not found.")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(s, k, v)
    db.commit()
    return _row(s)


@router.post("/sources/{sid}/retry")
def retry_source(sid: int, db: Session = Depends(get_db)):
    """Clears failure state and syncs now."""
    s = db.get(JobSource, sid)
    if not s:
        raise HTTPException(404, "Source not found.")
    s.consecutive_failures, s.next_sync, s.locked_until = 0, None, None
    db.commit()
    return run_source(db, s)


@router.post("/sources/{sid}/sync")
def sync_one(sid: int, db: Session = Depends(get_db)):
    s = db.get(JobSource, sid)
    if not s:
        raise HTTPException(404, "Source not found.")
    if s.locked_until and s.locked_until.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc):
        raise HTTPException(409, "This source is already syncing.")
    return run_source(db, s)


@router.post("/sync-due")
def sync_all(db: Session = Depends(get_db)):
    return {"results": sync_due(db)}


@router.get("/usage")
def usage(db: Session = Depends(get_db)):
    """This month's requests and metered credits per provider, with the configured cap and an estimated cost."""
    from datetime import datetime, timezone
    from sqlalchemy import func
    from ..config import settings
    from ..services.sync import monthly_caps
    start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = db.execute(select(JobSource.provider, JobSource.ats, func.count(SyncRun.id), func.sum(SyncRun.requests), func.sum(SyncRun.credits),
                             func.sum(SyncRun.fetched)).join(SyncRun, SyncRun.source_id == JobSource.id)
                      .where(SyncRun.started_at >= start).group_by(JobSource.provider, JobSource.ats)).all()
    agg: dict[str, dict] = {}
    for prov, ats, runs_n, req, cred, fetched in rows:
        a = agg.setdefault(prov or ats, {"runs": 0, "requests": 0, "credits": 0.0, "fetched": 0})
        a["runs"] += runs_n; a["requests"] += int(req or 0); a["credits"] += float(cred or 0); a["fetched"] += int(fetched or 0)
    caps, out = monthly_caps(), []
    for p, a in sorted(agg.items()):
        cap = caps.get(p)
        est = round(a["credits"] * settings.theirstack_credit_price_usd, 2) if p == "theirstack" else None
        out.append({"provider": p, **a, "credit_cap": cap, "credits_remaining": None if cap is None else max(0, cap - a["credits"]), "estimated_cost_usd": est})
    return {"month_start": start, "items": out}


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    """Everything the Admin screen shows, in one call."""
    from sqlalchemy import func
    from ..models import Opportunity, OpportunitySource
    latest = select(func.max(SyncRun.id)).group_by(SyncRun.source_id)
    last = {r.source_id: r for r in db.scalars(select(SyncRun).where(SyncRun.id.in_(latest)))}
    rows = []
    for s in db.scalars(select(JobSource).order_by(JobSource.company)):
        r = last.get(s.id)
        rows.append({**_row(s), "source_type": s.source_type, "config": s.config or {},
                     "last_run": None if not r else {"status": r.status, "fetched": r.fetched, "created": r.created, "updated": r.updated,
                                                     "closed": r.closed, "credits": r.credits, "finished_at": r.finished_at}})
    def bucket(x):
        return "disabled" if (not x["enabled"] and x["approval"] == "approved") else x["approval"] if x["approval"] != "approved" else x["health"]
    summary: dict[str, int] = {}
    for x in rows:
        summary[bucket(x)] = summary.get(bucket(x), 0) + 1
    opened = select(Opportunity.id).where(Opportunity.status == "open")
    by_provider = db.execute(select(OpportunitySource.provider, func.count(func.distinct(OpportunitySource.opportunity_id)))
                             .where(OpportunitySource.opportunity_id.in_(opened)).group_by(OpportunitySource.provider)).all()
    by_origin = db.execute(select(OpportunitySource.origin, func.count(func.distinct(OpportunitySource.opportunity_id)))
                           .where(OpportunitySource.opportunity_id.in_(opened), OpportunitySource.origin.is_not(None))
                           .group_by(OpportunitySource.origin).order_by(func.count(func.distinct(OpportunitySource.opportunity_id)).desc()).limit(10)).all()
    return {"summary": summary, "sources": rows, "usage": usage(db)["items"],
            "counts": {"open_listings": db.scalar(select(func.count()).select_from(Opportunity).where(Opportunity.status == "open")),
                       "embedded": db.scalar(select(func.count()).select_from(Opportunity).where(Opportunity.status == "open", Opportunity.embedding.is_not(None))),
                       "by_provider": [{"name": p or "unknown", "count": n} for p, n in sorted(by_provider, key=lambda t: -t[1])],
                       "by_origin": [{"name": o, "count": n} for o, n in by_origin]}}


@router.get("/quality")
def quality(db: Session = Depends(get_db)):
    """How complete the extracted data is, and terms that look like skills we don't know yet."""
    from ..services.analysis import quality_report, skill_candidates
    return {**quality_report(db), "suggested_skills": skill_candidates(db)}


@router.post("/reanalyze")
def reanalyze_all(db: Session = Depends(get_db)):
    """Re-reads every stored listing with the current skill list and rules (no network, vectors kept)."""
    from ..services.analysis import reanalyze
    return reanalyze(db, only_outdated=False)


@router.get("/runs")
def runs(source_id: int | None = None, limit: int = 50, db: Session = Depends(get_db)):
    q = select(SyncRun).order_by(SyncRun.id.desc()).limit(min(limit, 200))
    if source_id:
        q = q.where(SyncRun.source_id == source_id)
    return {"items": [{"id": r.id, "source_id": r.source_id, "status": r.status, "started_at": r.started_at,
                       "finished_at": r.finished_at, "fetched": r.fetched, "created": r.created, "updated": r.updated,
                       "closed": r.closed, "error": r.error} for r in db.scalars(q)]}
