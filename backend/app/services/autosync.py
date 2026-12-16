"""Registers the built-in source list and keeps every source fresh in the background."""
import json
import logging
import threading
import time
from pathlib import Path

from sqlalchemy import delete, select

from ..config import settings
from ..database import SessionLocal
from ..models import JobSource, Opportunity
from .embeddings import backfill
from .sync import sync_due

log = logging.getLogger("gofetch.autosync")
SEED = Path(__file__).resolve().parents[2] / "sources_seed.json"
QUERIES = Path(__file__).resolve().parents[2] / "queries_seed.json"


def _provider_ready(p: str) -> bool:
    """A query provider is registered only when its credentials are configured (and, for Adzuna, its terms accepted)."""
    return {"theirstack": bool(settings.theirstack_api_key),
            "adzuna": bool(settings.adzuna_app_id and settings.adzuna_app_key and settings.adzuna_terms_accepted),
            "jooble": bool(settings.jooble_api_key)}.get(p, False)


def register_seed_sources() -> int:
    n = 0
    with SessionLocal() as db:
        db.execute(delete(Opportunity).where(Opportunity.is_sample.is_(True)) if not settings.show_sample_data else select(1))
        for s in json.loads(SEED.read_text()):
            if not db.scalar(select(JobSource).where(JobSource.ats == s["ats"], JobSource.ats_id == s["ats_id"])):
                db.add(JobSource(company=s["company"], ats=s["ats"], provider=s["ats"], ats_id=s["ats_id"], career_url=s.get("career_url")))
                n += 1
        for q in json.loads(QUERIES.read_text()) if QUERIES.exists() else []:
            slug = q["name"].lower().replace(" ", "-").replace(":", "")
            if _provider_ready(q["provider"]) and not db.scalar(select(JobSource).where(JobSource.ats == q["provider"], JobSource.ats_id == slug)):
                db.add(JobSource(company=q["name"], ats=q["provider"], provider=q["provider"], ats_id=slug, source_type="query",
                                 config=q["config"], frequency_hours=q.get("frequency_hours", 24)))
                n += 1
        db.commit()
    return n


def run_cycle():
    try:
        with SessionLocal() as db:
            from .analysis import reanalyze
            reanalyze(db)                      # no-op unless the analysis was upgraded since a listing was stored
    except Exception:
        log.exception("re-analysis failed")
    with SessionLocal() as db:
        results = sync_due(db)
        embedded = backfill(db)
    if settings.discovery_enabled:
        try:
            with SessionLocal() as db:
                from .discovery import discover_from_listings
                discover_from_listings(db)
        except Exception:
            log.exception("discovery failed")
    ok = sum(1 for r in results if r.get("ok"))
    log.info("sync cycle: %d sources ok, %d failed, %d listings embedded", ok, len(results) - ok, embedded)


def _loop():
    while True:
        try:
            run_cycle()
        except Exception:
            log.exception("sync cycle crashed")
        time.sleep(settings.sync_interval_minutes * 60)


def _digest_loop():
    from .email import send_due_digests
    while True:
        try:
            with SessionLocal() as db:
                for r in send_due_digests(db):
                    log.info("digest: %s", r)
        except Exception:
            log.exception("digest check failed")
        time.sleep(settings.digest_check_minutes * 60)


def start():
    from ..main import _config_summary
    c = _config_summary()
    log.info("config: env files=%s | providers active=%s | admin emails set=%s", c["env_files_found"] or "NONE FOUND",
             [p for p, on in c["providers_active"].items() if on] or "none", c["admin_emails_configured"])
    log.info("registered %d new sources", register_seed_sources())
    threading.Thread(target=_loop, daemon=True, name="autosync").start()
    threading.Thread(target=_digest_loop, daemon=True, name="digests").start()     # its own short clock: emails go out near the chosen hour
