import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import JobSource, Opportunity, OpportunitySource
from ..sources import ADAPTERS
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
    adapter = adapter or ADAPTERS[source.ats](source.ats_id, source.company)
    try:
        raws = adapter.collect()
    except Exception as exc:  # network or parsing failure: keep existing listings untouched
        log.warning("source %s failed: %s", source.company, exc)
        source.health, source.last_error = "failing", str(exc)[:500]
        source.next_sync = now + timedelta(hours=1)
        db.commit()
        return {"ok": False, "error": source.last_error}

    created = updated = 0
    same = list(db.scalars(select(Opportunity).where(Opportunity.company == source.company)))   # loaded once per source
    seen: set[int] = set()
    changed: set[int] = set()
    for raw in raws:
        if not raw.title or not raw.url:
            continue
        data = normalize(raw, source.ats)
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
            db.add(OpportunitySource(opportunity_id=o.id, source_id=source.id, url=raw.url, external_id=raw.external_id))
        seen.add(o.id)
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
    source.last_success = now
    source.next_sync = now + timedelta(hours=source.frequency_hours)
    db.commit()
    return {"ok": True, "created": created, "updated": updated, "closed": closed}


def sync_due(db: Session) -> list[dict]:
    now = datetime.now(timezone.utc)
    out = []
    for s in db.scalars(select(JobSource)).all():
        if s.next_sync is None or s.next_sync.replace(tzinfo=timezone.utc) <= now:
            out.append({"source": s.company, **sync_source(db, s)})
    return out
