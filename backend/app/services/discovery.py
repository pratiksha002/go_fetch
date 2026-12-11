"""Finds company job boards we don't know yet, validates them, and registers them.

Signals, cheapest and safest first:
1. URLs we already hold: an aggregator listing whose apply link is a board URL (boards.greenhouse.io/<slug>/jobs/1)
   names the board directly. No crawling involved.
2. A company's careers page, fetched only if robots.txt allows it, searched for links to supported boards.
Nothing is trusted blindly: a candidate must pass the connector's own validation (a real, successful fetch) before it
is registered, and is only approved automatically when it is a supported public ATS feed. Everything else waits for an admin.
"""
import logging
import re
from urllib.parse import parse_qs, urlsplit
from urllib.robotparser import RobotFileParser

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import JobSource, Opportunity, OpportunitySource
from ..sources import get_connector
from . import http
from .http import SourceError, run_sync

log = logging.getLogger("gofetch.discovery")
RESERVED = {"www", "jobs", "careers", "career", "app", "api", "embed", "j", "apply", "static", "assets", "help", "support", "blog", "about"}
PERMANENT = ("not_found", "auth", "config", "parse")           # a validation failure of these kinds is final
URL_RE = re.compile(r"https?://[^\s\"'<>\\)]+", re.I)


def detect_board(url: str | None) -> tuple[str, str] | None:
    """(provider, slug) when the URL points into a supported ATS board, else None."""
    try:
        u = urlsplit((url or "").strip())
    except ValueError:
        return None
    host, parts = u.netloc.lower().split(":")[0], [p for p in u.path.split("/") if p]
    first = parts[0].lower() if parts else ""
    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io", "boards.eu.greenhouse.io", "job-boards.eu.greenhouse.io"):
        slug = (parse_qs(u.query).get("for") or [""])[0].lower() if first == "embed" else first
        return ("greenhouse", slug) if slug and slug not in RESERVED else None
    for provider, hosts in (("lever", ("jobs.lever.co", "jobs.eu.lever.co")), ("ashby", ("jobs.ashbyhq.com",)),
                            ("workable", ("apply.workable.com",))):
        if host in hosts:
            return (provider, first) if first and first not in RESERVED else None
    for provider, suffix in (("recruitee", ".recruitee.com"), ("teamtailor", ".teamtailor.com"), ("breezy", ".breezy.hr")):
        if host.endswith(suffix):
            sub = host[: -len(suffix)]
            if sub and "." not in sub and sub not in RESERVED:
                return provider, sub
    return None


def links_in(text: str) -> set[tuple[str, str]]:
    return {b for m in URL_RE.findall(text or "") if (b := detect_board(m.rstrip(".,;")))}


async def boards_on_page(url: str) -> set[tuple[str, str]]:
    """Fetch a careers page (only if robots.txt permits) and return the supported boards it links to."""
    u = urlsplit(url)
    robots = RobotFileParser()
    try:
        robots.parse((await http.get_text(f"{u.scheme}://{u.netloc}/robots.txt", retries=1)).splitlines())
    except SourceError as exc:
        if exc.kind not in ("not_found",):          # no robots.txt = no restrictions; any other failure = don't crawl
            raise
        robots.parse([])
    if not robots.can_fetch(settings.user_agent.split("/")[0], url):
        raise SourceError("config", f"robots.txt disallows fetching {url}")
    return links_in(await http.get_text(url, retries=1))


def _known(db: Session) -> set[tuple[str, str]]:
    return {((s.provider or s.ats), s.ats_id.lower()) for s in db.scalars(select(JobSource))}


def register_candidates(db: Session, found: dict[tuple[str, str], tuple[str, str]], limit: int | None = None) -> dict:
    """found: (provider, slug) -> (company name, URL it was found at). Validates and registers new boards."""
    limit = settings.discovery_max_new_per_cycle if limit is None else limit
    known, out = _known(db), {"registered": [], "pending": [], "rejected": [], "skipped": 0, "deferred": 0}
    for (provider, slug), (company, origin) in sorted(found.items()):
        if (provider, slug) in known:
            continue
        if len(out["registered"]) + len(out["pending"]) >= limit:
            out["deferred"] += 1
            continue
        ok, msg = run_sync(get_connector(provider)(slug, company).validate_source())
        if not ok and msg.split(":")[0] not in PERMANENT:
            out["skipped"] += 1                      # transient failure: try again next cycle, record nothing
            continue
        approval = ("approved" if settings.auto_approve_discovered else "pending") if ok else "rejected"
        db.add(JobSource(company=company, ats=provider, provider=provider, ats_id=slug, approval=approval, discovered_from=origin[:500],
                         health="new" if ok else "failing", last_error=None if ok else msg[:500], enabled=ok))
        db.commit()
        known.add((provider, slug))
        out[{"approved": "registered", "pending": "pending", "rejected": "rejected"}[approval]].append(f"{provider}:{slug}")
    return out


def discover_from_listings(db: Session, limit: int | None = None) -> dict:
    """Mine URLs we already stored (apply links and provenance links) for boards we don't track yet."""
    known, found = _known(db), {}
    rows = list(db.execute(select(OpportunitySource.url, Opportunity.company).join(Opportunity).where(Opportunity.status == "open")))
    rows += list(db.execute(select(Opportunity.apply_url, Opportunity.company).where(Opportunity.status == "open")))
    for url, company in rows:
        b = detect_board(url)
        if b and b not in known and b not in found:
            found[b] = (company or b[1].replace("-", " ").title(), url)
    result = register_candidates(db, found, limit)
    result["candidates"] = len(found)
    log.info("discovery: %s", result)
    return result


def discover_from_pages(db: Session, urls: list[str], company: str | None = None) -> dict:
    found, errors = {}, {}
    for url in urls:
        try:
            for b in run_sync(boards_on_page(url)):
                found.setdefault(b, (company or b[1].replace("-", " ").title(), url))
        except SourceError as exc:
            errors[url] = str(exc)
    result = register_candidates(db, found)
    result.update(candidates=len(found), errors=errors)
    return result
