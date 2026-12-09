from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

import httpx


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


class SourceAdapter(ABC):
    name = "base"

    def __init__(self, ats_id: str, company: str, fetch=None):
        self.ats_id, self.company = ats_id, company
        self._fetch = fetch or self._http_get

    @staticmethod
    def _http_get(url: str):
        r = httpx.get(url, timeout=20, headers={"User-Agent": "GoFetchBot/0.1 (+contact: set-your-email)"})
        r.raise_for_status()
        return r.json()

    @abstractmethod
    def collect(self) -> list[RawJob]:
        """Fetch and parse jobs from the source's public API."""

    def health_check(self) -> bool:
        try:
            self.collect()
            return True
        except Exception:
            return False
