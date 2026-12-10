from .base import BaseJobSource, RawJob, parse_dt
from .registry import register


@register
class AshbyAdapter(BaseJobSource):
    provider = "ashby"

    async def fetch_jobs(self, query=None):
        data = await self._get(f"https://api.ashbyhq.com/posting-api/job-board/{self.ats_id}")
        out = []
        for j in data.get("jobs", []):
            if j.get("isListed") is False:
                continue
            out.append(RawJob(external_id=str(j.get("id", j.get("jobUrl", ""))), title=j.get("title", ""), company=self.company,
                              url=j.get("applyUrl") or j.get("jobUrl", ""), location=j.get("location") or "",
                              description=j.get("descriptionPlain", ""), employment_type=j.get("employmentType") or "",
                              remote_flag=j.get("isRemote"), published_at=parse_dt(j.get("publishedAt"))))
        return out
