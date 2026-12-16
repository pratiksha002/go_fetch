import html
import inspect
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parsedate_to_datetime

from ..services import http
from ..services.http import SourceError, run_sync


@dataclass
class RawJob:
    external_id: str
    title: str
    company: str
    url: str
    location: str = ""
    description: str = ""
    employment_type: str = ""
    remote_flag: bool | None = None
    published_at: datetime | None = None
    extra: dict = field(default_factory=dict)


def domain_of(url: str | None) -> str | None:
    from urllib.parse import urlsplit
    host = urlsplit(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else (host or None)


_BLOCK_END = re.compile(r"</(?:p|div|li|h[1-6]|ul|ol|tr|section|article)\s*>|<br\s*/?>", re.I)


def plain_text(s: str) -> str:
    """HTML to text, keeping paragraph and bullet breaks (they tell requirements from nice-to-haves)."""
    t = html.unescape(s or "")                      # some boards (Greenhouse) deliver entity-encoded HTML
    t = _BLOCK_END.sub("\n", t)
    t = re.sub(r"<li[^>]*>", "\n- ", t, flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    t = re.sub(r"[ \t\r\f\v\u00a0]+", " ", t)
    t = re.sub(r"\s*\n\s*", "\n", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def parse_dt(s) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        try:
            return parsedate_to_datetime(str(s))
        except (TypeError, ValueError):
            return None


class BaseJobSource(ABC):
    """Contract every provider implements. `ats_id` identifies the board (or the query config for aggregators)."""
    provider = "base"
    source_type = "board"          # board | query | api

    def __init__(self, ats_id: str, company: str, fetch=None, config: dict | None = None):
        self.ats_id, self.company, self.config = ats_id, company, config or {}
        self._fetch = fetch        # optional override (sync or async) used by tests and custom transports
        self.state: dict = {}                       # provider cursor saved by the scheduler between runs
        self.next_state: dict | None = None         # set by a connector after a successful fetch
        self.budget_remaining: float | None = None  # credits left this month, set by the scheduler for metered providers
        self.usage = {"requests": 0, "credits": 0.0}

    async def _get(self, url: str, text: bool = False, **kw):
        self.usage["requests"] += 1
        if self._fetch:
            r = self._fetch(url)
            return await r if inspect.isawaitable(r) else r
        return await (http.get_text(url, **kw) if text else http.get_json(url, **kw))

    async def _post(self, url: str, body: dict, **kw):
        self.usage["requests"] += 1
        if self._fetch:
            r = self._fetch(url, json=body)
            return await r if inspect.isawaitable(r) else r
        return await http.post_json(url, body, **kw)

    async def validate_source(self) -> tuple[bool, str]:
        """Cheap check that the board exists and answers. Never raises."""
        try:
            jobs = await self.fetch_jobs()
            return True, f"{len(jobs)} jobs"
        except SourceError as exc:
            return False, str(exc)

    @abstractmethod
    async def fetch_jobs(self, query: dict | None = None) -> list[RawJob]:
        """Fetch every listing (following pagination). Raise SourceError on failure."""

    def normalize_job(self, raw: RawJob) -> dict:
        from ..services.normalize import normalize
        return normalize(raw, self.provider)

    def collect(self) -> list[RawJob]:      # legacy synchronous entry point
        return run_sync(self.fetch_jobs())


SourceAdapter = BaseJobSource               # backward-compatible name
