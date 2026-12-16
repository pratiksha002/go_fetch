import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import JobSource, Opportunity, OpportunitySource, SyncRun
from ..sources import get_connector
from .http import SourceError, run_sync
from .normalize import canonical_url, norm_company, normalize, titles_similar

log = logging.getLogger("gofetch.sync")
FUZZY_CONFIDENCE = 0.85


def _flat(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "").strip()
QUERY_MAX_AGE_DAYS = 45          # aggregator-only listings are closed after this age, since their result sets are partial


def monthly_caps() -> dict[str, float]:
    return {"theirstack": settings.theirstack_monthly_credit_cap}


def credits_used_this_month(db: Session, provider: str) -> float:
    start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    ids = select(JobSource.id).where(or_(JobSource.provider == provider, JobSource.ats == provider))
    return float(db.scalar(select(func.coalesce(func.sum(SyncRun.credits), 0)).where(
        SyncRun.source_id.in_(ids), SyncRun.started_at >= start)) or 0)


def _group(db: Session, cache: dict, company: str) -> list:
    """Existing listings of one company, loaded once per sync (aggregators return many companies)."""
    key = norm_company(company)
    if key not in cache:
        cache[key] = list(db.scalars(select(Opportunity).where(or_(Opportunity.company_norm == key, Opportunity.company == company))))
    return cache[key]


def _find_existing(data: dict, same: list):
    """Returns (listing, confidence). 1.0 = same key or URL; lower = fuzzy title+city match inside the same company."""
    for c in same:
        if c.canonical_key == data["canonical_key"]:
            return c, 1.0
    cu = canonical_url(data["apply_url"])
    for c in same:
        if cu and canonical_url(c.apply_url) == cu:
            return c, 1.0
    for c in same:
        if (c.city or "") == (data["city"] or "") and titles_similar(c.title, data["title"]):
            return c, FUZZY_CONFIDENCE
    return None, 0.0


def sync_source(db: Session, source: JobSource, adapter=None) -> dict:
    now = datetime.now(timezone.utc)
    provider = source.provider or source.ats
    is_board = (source.source_type or "board") == "board"
    try:
        if adapter is None:
            adapter = get_connector(provider)(source.ats_id, source.company, config=source.config)
            adapter.state = dict(source.state or {})
            cap = monthly_caps().get(provider)
            if cap is not None:
                adapter.budget_remaining = max(0.0, cap - credits_used_this_month(db, provider))
        raws = run_sync(adapter.fetch_jobs()) if hasattr(adapter, "fetch_jobs") else adapter.collect()
    except Exception as exc:  # network, auth, budget or parsing failure: existing listings stay untouched
        log.warning("source %s failed: %s", source.company, exc)
        source.health, source.last_error = "failing", str(exc)[:500]
        source.consecutive_failures = (source.consecutive_failures or 0) + 1
        permanent = isinstance(exc, SourceError) and exc.kind in ("not_found", "config", "budget")
        source.next_sync = now + timedelta(hours=24 if permanent else min(2 ** source.consecutive_failures, 24))
        if isinstance(exc, SourceError) and exc.kind == "budget":      # not a fault: wait for the credits to renew
            source.health, source.consecutive_failures = "paused", 0
            source.last_error = "Monthly credit cap reached. Resumes next month (or raise the cap in .env)."
            source.next_sync = (now.replace(day=1, hour=0, minute=0, second=0, microsecond=0) + timedelta(days=32)).replace(day=1)
        db.commit()
        return {"ok": False, "error": source.last_error, "fetched": 0, **_usage(adapter)}

    created = updated = 0
    seen: set[int] = set()
    changed: set[int] = set()
    groups: dict[str, list] = {}
    links = {(l.opportunity_id, l.external_id): l for l in db.scalars(select(OpportunitySource).where(OpportunitySource.source_id == source.id))}
    seen_ext: set[str] = set()
    for raw in raws:
        if not raw.title or not raw.url or raw.external_id in seen_ext:      # providers can repeat a job within one fetch (paging shifts)
            continue
        seen_ext.add(raw.external_id)
        data = normalize(raw, provider)
        same = _group(db, groups, data["company"])
        o, confidence = _find_existing(data, same)
        if o is None:
            o = Opportunity(**data, company_norm=norm_company(data["company"]), source_name=source.company if is_board else provider, first_seen=now)
            db.add(o)
            db.flush()
            same.append(o)
            created += 1
            confidence = 1.0
        else:
            # a board's own record is the authority; aggregators never overwrite it with their (shorter) text
            if is_board or not o.description:
                if (_flat(o.description), o.title) != (_flat(data["description"]), data["title"].strip()):
                    changed.add(o.id)
                for k in ("title", "description", "skills", "mode", "city", "country", "grad_years", "min_experience", "published_at",
                          "preferred_skills", "degree_required", "level", "employment_type", "analysis_version"):
                    setattr(o, k, data[k])
            o.status = "open"
            updated += 1
        o.last_seen = o.last_verified = now
        link = links.get((o.id, raw.external_id))
        if link:
            link.last_seen = now
        else:
            link = OpportunitySource(opportunity_id=o.id, source_id=source.id, url=raw.url, external_id=raw.external_id, provider=provider,
                                     origin=raw.extra.get("origin"), first_seen=now, last_seen=now, confidence=confidence)
            db.add(link)
            links[(o.id, raw.external_id)] = link
        seen.add(o.id)
        if len(seen) % 100 == 0:
            db.commit()          # keep write locks short on big result sets

    for o in db.scalars(select(Opportunity).where(Opportunity.id.in_(changed))) if changed else []:
        o.embedding = None       # text changed: the background backfill re-embeds it
    db.commit()

    closed = 0
    if is_board:
        # a full board listing: whatever is missing from a successful fetch is closed
        for o in db.scalars(select(Opportunity).join(OpportunitySource).where(OpportunitySource.source_id == source.id,
                                                                              Opportunity.status == "open")).unique():
            if o.id not in seen:
                o.status, closed = "closed", closed + 1
    else:
        # partial result sets prove nothing about absent jobs: only age out listings that no board vouches for
        cutoff = now - timedelta(days=int((source.config or {}).get("max_age_days", QUERY_MAX_AGE_DAYS)))
        board_backed = select(OpportunitySource.opportunity_id).join(JobSource, JobSource.id == OpportunitySource.source_id).where(
            JobSource.source_type == "board")
        for o in db.scalars(select(Opportunity).join(OpportunitySource).where(
                OpportunitySource.source_id == source.id, Opportunity.status == "open", Opportunity.id.not_in(board_backed))).unique():
            ref = o.published_at or o.first_seen
            if ref is not None and ref.replace(tzinfo=timezone.utc) < cutoff:
                o.status, closed = "closed", closed + 1
    source.health, source.last_error = "ok", None
    source.consecutive_failures = 0
    source.last_success = now
    if getattr(adapter, "next_state", None):
        source.state = adapter.next_state
    source.next_sync = now + timedelta(hours=source.frequency_hours)
    db.commit()
    return {"ok": True, "fetched": len(raws), "created": created, "updated": updated, "closed": closed, **_usage(adapter)}


def _usage(adapter) -> dict:
    u = getattr(adapter, "usage", None) or {}
    return {"requests": u.get("requests", 0), "credits": u.get("credits", 0.0)}


def sync_due(db: Session) -> list[dict]:
    from .scheduler import run_due      # lease-based; safe with several workers
    return run_due(db)
