import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import JobSource, Opportunity, OpportunitySource
from ..sources import get_connector
from .http import SourceError, run_sync
from .normalize import canonical_url, norm_company, normalize, titles_similar

log = logging.getLogger("gofetch.sync")


def _find_existing(db: Session, data: dict, same: list):
    for c in same:
        if c.canonical_key == data["canonical_key"]:
            return c
    cu = canonical_url(data["apply_url"])
    # fall back to URL match, then fuzzy title match inside the same company
    for c in same:
        if cu and canonical_url(c.apply_url) == cu:
            return c
    for c in same:
        if (c.city or "") == (data["city"] or "") and titles_similar(c.title, data["title"]):
            return c
    return None


def sync_source(db: Session, source: JobSource, adapter=None) -> dict:
    now = datetime.now(timezone.utc)
    provider = source.provider or source.ats
    try:
        adapter = adapter or get_connector(provider)(source.ats_id, source.company, config=source.config)
        raws = run_sync(adapter.fetch_jobs()) if hasattr(adapter, "fetch_jobs") else adapter.collect()
    except Exception as exc:  # network, auth or parsing failure: existing listings stay untouched
        log.warning("source %s failed: %s", source.company, exc)
        source.health, source.last_error = "failing", str(exc)[:500]
        source.consecutive_failures = (source.consecutive_failures or 0) + 1
        permanent = isinstance(exc, SourceError) and exc.kind in ("not_found", "config")
        source.next_sync = now + timedelta(hours=24 if permanent else min(2 ** source.consecutive_failures, 24))
        db.commit()
        return {"ok": False, "error": source.last_error, "fetched": 0}

    created = updated = 0
    same = list(db.scalars(select(Opportunity).where(Opportunity.company == source.company)))   # loaded once per source
    seen: set[int] = set()
    changed: set[int] = set()
    for raw in raws:
        if not raw.title or not raw.url:
            continue
        data = normalize(raw, provider)
        o = _find_existing(db, data, same)
        if o is None:
            o = Opportunity(**data, source_name=source.company, first_seen=now)
            db.add(o)
            db.flush()
            same.append(o)
            created += 1
        else:
            if (o.description, o.title) != (data["description"], data["title"].strip()):
                changed.add(o.id)
            for k in ("title", "description", "skills", "mode", "city", "country", "grad_years", "min_experience", "published_at"):
                setattr(o, k, data[k])
            o.status = "open"
            updated += 1
        o.last_seen = o.last_verified = now
        if not db.scalar(select(OpportunitySource).where(OpportunitySource.opportunity_id == o.id,
                                                          OpportunitySource.source_id == source.id,
                                                          OpportunitySource.external_id == raw.external_id)):
            db.add(OpportunitySource(opportunity_id=o.id, source_id=source.id, url=raw.url, external_id=raw.external_id,
                                     provider=provider, first_seen=now, last_seen=now, confidence=1.0))
        seen.add(o.id)
        for link in db.scalars(select(OpportunitySource).where(OpportunitySource.opportunity_id == o.id, OpportunitySource.source_id == source.id)):
            link.last_seen = now
        if len(seen) % 100 == 0:
            db.commit()          # keep write locks short on big boards

    db.commit()          # release the write lock before the slow embedding step
    from .embeddings import embed_opportunities
    embed_opportunities(db, [o for o in db.scalars(select(Opportunity).where(Opportunity.id.in_(seen))) if o.embedding is None or o.id in changed])

    # listings that vanished from this source are closed, never recommended again
    closed = 0
    for o in db.scalars(select(Opportunity).join(OpportunitySource).where(OpportunitySource.source_id == source.id,
                                                                          Opportunity.status == "open")).unique():
        if o.id not in seen:
            o.status, closed = "closed", closed + 1
    source.health, source.last_error = "ok", None
    source.consecutive_failures = 0
    source.last_success = now
    source.next_sync = now + timedelta(hours=source.frequency_hours)
    db.commit()
    return {"ok": True, "fetched": len(raws), "created": created, "updated": updated, "closed": closed}


def sync_due(db: Session) -> list[dict]:
    from .scheduler import run_due      # lease-based; safe with several workers
    return run_due(db)
