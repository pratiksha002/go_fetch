"""Run: python -m app.workers.discovery_worker  (loops; swap for Celery Beat later)."""
import logging
import time

from ..database import SessionLocal
from ..models import User
from ..services.email import send_daily_digest
from ..services.sync import sync_due
from sqlalchemy import select

log = logging.getLogger("gofetch.worker")


def run_once():
    with SessionLocal() as db:
        log.info("sync results: %s", sync_due(db))
        for u in db.scalars(select(User).where(User.verified.is_(True))):
            log.info("digest %s: %s", u.email, send_daily_digest(db, u))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    while True:
        run_once()
        time.sleep(3600)
