from .base import BaseJobSource, RawJob, parse_dt, plain_text
from .registry import register


@register
class GreenhouseAdapter(BaseJobSource):
    provider = "greenhouse"

    async def fetch_jobs(self, query=None):
        data = await self._get(f"https://boards-api.greenhouse.io/v1/boards/{self.ats_id}/jobs?content=true")
        return [RawJob(external_id=str(j["id"]), title=j.get("title", ""), company=self.company,
                       url=j.get("absolute_url", ""), location=(j.get("location") or {}).get("name", ""),
                       description=plain_text(j.get("content", "")), published_at=parse_dt(j.get("updated_at")))
                for j in data.get("jobs", [])]
