"""Run: python -m app.workers.discovery_worker
Syncs due sources and sends digests. Safe to run beside the API's AUTO_SYNC thread because both claim sources
through the same database lease; still, set AUTO_SYNC=false on the API when a worker is deployed."""
import logging
import time

from ..config import settings
from ..database import SessionLocal
from ..services.autosync import run_cycle, register_seed_sources
from ..services.email import send_due_digests

log = logging.getLogger("gofetch.worker")


def digest_loop():
    while True:
        try:
            with SessionLocal() as db:
                for r in send_due_digests(db):
                    log.info("digest: %s", r)
        except Exception:
            log.exception("digest check failed")
        time.sleep(settings.digest_check_minutes * 60)


if __name__ == "__main__":
    import threading
    logging.basicConfig(level=logging.INFO)
    log.info("registered %d new sources", register_seed_sources())
    threading.Thread(target=digest_loop, daemon=True, name="digests").start()      # digests keep their own, shorter, clock
    while True:
        run_cycle()
        time.sleep(settings.sync_interval_minutes * 60)
