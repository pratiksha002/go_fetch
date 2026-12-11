from datetime import datetime, timezone

from ..config import settings
from ..services.http import SourceError
from .base import BaseJobSource, RawJob, domain_of, parse_dt
from .registry import register

URL = "https://api.theirstack.com/v1/jobs/search"


@register
class TheirStackAdapter(BaseJobSource):
    """TheirStack job-search API (aggregates LinkedIn, Indeed and ATS postings; api key required).
    Metered: 1 credit per job returned. Source attribution is kept: `source_url`'s domain is stored as the origin.
    Each run fetches only jobs discovered since the last successful run, so no job is paid for twice.
    config: {"filters": {...TheirStack job filters...}, "page_size": 25, "max_pages": 4, "max_results": 100}
    Free plan limits: 25 results per page, first 5 pages only."""
    provider = "theirstack"
    source_type = "query"

    async def fetch_jobs(self, query=None):
        key = settings.theirstack_api_key
        if not key:
            raise SourceError("config", "THEIRSTACK_API_KEY is not set")
        budget = self.config.get("max_results", settings.theirstack_max_results_per_run)
        if self.budget_remaining is not None:
            budget = min(budget, int(self.budget_remaining))
        if budget <= 0:
            raise SourceError("budget", "TheirStack monthly credit cap reached")
        started = datetime.now(timezone.utc)
        filters = dict(self.config.get("filters") or {})
        since = (self.state or {}).get("discovered_at_gte")
        if since and not self.config.get("full_refresh"):
            filters["discovered_at_gte"] = since                      # incremental: only new discoveries
        elif not any(k in filters for k in ("posted_at_max_age_days", "posted_at_gte", "discovered_at_gte")):
            filters["posted_at_max_age_days"] = 30                    # TheirStack requires a date filter
        page_size = min(int(self.config.get("page_size", 25)), budget)
        out, page = [], 0
        while len(out) < budget and page < int(self.config.get("max_pages", 4)):
            body = {**filters, "limit": min(page_size, budget - len(out)), "page": page, "include_total_results": False}
            data = await self._post(URL, body, headers={"Authorization": f"Bearer {key}"})
            rows = data.get("data") or []
            self.usage["credits"] += len(rows)                       # 1 credit per job returned
            for j in rows:
                if j.get("closed_at") or not j.get("job_title"):
                    continue
                url = j.get("final_url") or j.get("url") or j.get("source_url")
                if not url:
                    continue
                work = "remote" if j.get("remote") else "hybrid" if j.get("hybrid") else ""
                out.append(RawJob(external_id=str(j["id"]), title=j["job_title"].strip(), company=j.get("company") or "Unknown",
                                  url=url, location=j.get("long_location") or j.get("location") or j.get("short_location") or "",
                                  description=j.get("description") or "", employment_type=" ".join(j.get("employment_statuses") or []),
                                  remote_flag=True if j.get("remote") else None, published_at=parse_dt(j.get("date_posted")),
                                  extra={"workplace": work, "country": j.get("country_code"),
                                         "origin": domain_of(j.get("source_url") or j.get("url"))}))
            if len(rows) < body["limit"]:
                break
            page += 1
        self.next_state = {"discovered_at_gte": started.strftime("%Y-%m-%dT%H:%M:%SZ")}
        return out
