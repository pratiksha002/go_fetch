from datetime import datetime, timezone

from .base import BaseJobSource, RawJob
from .registry import register


@register
class LeverAdapter(BaseJobSource):
    provider = "lever"

    async def fetch_jobs(self, query=None):
        data = await self._get(f"https://api.lever.co/v0/postings/{self.ats_id}?mode=json")
        out = []
        for j in data:
            cat = j.get("categories") or {}
            ts = j.get("createdAt")
            out.append(RawJob(external_id=str(j["id"]), title=j.get("text", ""), company=self.company,
                              url=j.get("hostedUrl") or j.get("applyUrl", ""), location=cat.get("location") or "",
                              description=j.get("descriptionPlain", ""), employment_type=cat.get("commitment") or "",
                              extra={"country": j.get("country"), "workplace": j.get("workplaceType")},
                              published_at=datetime.fromtimestamp(ts / 1000, timezone.utc) if ts else None))
        return out
