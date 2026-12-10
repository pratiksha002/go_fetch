"""Run: python -m app.workers.discovery_worker
Syncs due sources and sends digests. Safe to run beside the API's AUTO_SYNC thread because both claim sources
through the same database lease; still, set AUTO_SYNC=false on the API when a worker is deployed."""
import logging
import time

from sqlalchemy import select

from ..config import settings
from ..database import SessionLocal
from ..models import User
from ..services.autosync import run_cycle, register_seed_sources
from ..services.email import send_daily_digest

log = logging.getLogger("gofetch.worker")


def run_once():
    run_cycle()
    with SessionLocal() as db:
        for u in db.scalars(select(User).where(User.verified.is_(True))):
            log.info("digest %s: %s", u.email, send_daily_digest(db, u))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    log.info("registered %d new sources", register_seed_sources())
    while True:
        run_once()
        time.sleep(settings.sync_interval_minutes * 60)
