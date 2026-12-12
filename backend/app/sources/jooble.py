from ..config import settings
from ..services.http import SourceError
from .base import BaseJobSource, RawJob, parse_dt, plain_text
from .registry import register


@register
class JoobleAdapter(BaseJobSource):
    """Jooble REST API (POST https://jooble.org/api/<key>; key is region-specific). Results carry a short snippet
    rather than the full description. Commercial-use terms are not verified: confirm them before relying on it.
    config: {"keywords": "intern", "location": "India", "pages": 3, "results_per_page": 50}"""
    provider = "jooble"
    source_type = "query"

    async def fetch_jobs(self, query=None):
        if not settings.jooble_api_key:
            raise SourceError("config", "JOOBLE_API_KEY is not set")
        c, out = self.config, []
        for page in range(1, int(c.get("pages", 3)) + 1):
            body = {"keywords": c.get("keywords", ""), "location": c.get("location", ""), "page": str(page),
                    "ResultOnPage": str(c.get("results_per_page", 50))}
            data = await self._post(f"https://{settings.jooble_host}/api/{settings.jooble_api_key}", body)
            rows = data.get("jobs") or []
            for j in rows:
                if not j.get("title") or not j.get("link"):
                    continue
                out.append(RawJob(external_id=str(j.get("id") or j["link"]), title=plain_text(j["title"]), company=j.get("company") or "Unknown",
                                  url=j["link"], location=j.get("location") or "", description=plain_text(j.get("snippet", "")),
                                  employment_type=j.get("type") or "", published_at=parse_dt(j.get("updated")),
                                  extra={"origin": j.get("source") or "jooble"}))
            if len(rows) < int(c.get("results_per_page", 50)):
                break
        return out
