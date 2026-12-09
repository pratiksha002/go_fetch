import html
import re
from datetime import datetime

from .base import RawJob, SourceAdapter


def _plain(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(s or ""))).strip()


def _dt(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except ValueError:
        return None


class GreenhouseAdapter(SourceAdapter):
    name = "greenhouse"

    def collect(self):
        data = self._fetch(f"https://boards-api.greenhouse.io/v1/boards/{self.ats_id}/jobs?content=true")
        return [RawJob(external_id=str(j["id"]), title=j.get("title", ""), company=self.company,
                       url=j.get("absolute_url", ""), location=(j.get("location") or {}).get("name", ""),
                       description=_plain(j.get("content", "")), published_at=_dt(j.get("updated_at")))
                for j in data.get("jobs", [])]
