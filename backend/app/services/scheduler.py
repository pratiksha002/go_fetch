"""Lease-based scheduling. A source is claimed with an atomic UPDATE, so two workers (or the API's autosync
thread plus a worker process) can never sync the same source at the same time."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from ..models import JobSource, SyncRun
from .sync import sync_source

log = logging.getLogger("gofetch.scheduler")
LEASE_SECONDS = 900


def _now():
    return datetime.now(timezone.utc)


def claim_due(db: Session, limit: int = 25, now: datetime | None = None, lease: int = LEASE_SECONDS) -> list[JobSource]:
    now = now or _now()
    ids = db.scalars(select(JobSource.id).where(
        JobSource.enabled.is_(True), JobSource.approval == "approved",
        or_(JobSource.next_sync.is_(None), JobSource.next_sync <= now),
        or_(JobSource.locked_until.is_(None), JobSource.locked_until < now),
    ).order_by(JobSource.next_sync).limit(limit)).all()
    claimed = []
    for sid in ids:
        res = db.execute(update(JobSource).where(
            JobSource.id == sid, or_(JobSource.locked_until.is_(None), JobSource.locked_until < now)
        ).values(locked_until=now + timedelta(seconds=lease)))
        db.commit()
        if res.rowcount == 1:          # another worker may have won the race for this source
            claimed.append(db.get(JobSource, sid))
    return claimed


def run_source(db: Session, source: JobSource) -> dict:
    run = SyncRun(source_id=source.id)
    db.add(run)
    db.commit()
    try:
        result = sync_source(db, source)
    except Exception as exc:               # a crashing connector must not stop the others
        log.exception("source %s crashed", source.company)
        db.rollback()
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:500]}
        source = db.get(JobSource, source.id)
        source.health, source.last_error = "failing", result["error"]
        source.consecutive_failures = (source.consecutive_failures or 0) + 1
        source.next_sync = _now() + timedelta(hours=min(2 ** source.consecutive_failures, 24))
    finally:
        source.locked_until = None
    run.finished_at = _now()
    run.status = "ok" if result.get("ok") else "failed"
    run.fetched, run.created = result.get("fetched", 0), result.get("created", 0)
    run.updated, run.closed, run.error = result.get("updated", 0), result.get("closed", 0), result.get("error")
    run.requests, run.credits = result.get("requests", 0), result.get("credits", 0.0)
    db.commit()
    return result


def run_due(db: Session, limit: int = 25) -> list[dict]:
    out = []
    for _ in range(limit):
        claimed = claim_due(db, 1)          # one at a time: a source waiting in the queue is never locked meanwhile
        if not claimed:
            break
        out.append({"source": claimed[0].company, **run_source(db, claimed[0])})
    return out
