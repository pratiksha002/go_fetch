from .base import BaseJobSource, RawJob, plain_text
from .registry import register

PAGE = 20          # Workday returns at most 20 postings per request


@register
class WorkdayAdapter(BaseJobSource):
    """EXPERIMENTAL. Workday's career-site JSON (POST .../wday/cxs/<tenant>/<site>/jobs) is what public career pages call,
    but it is not a documented public contract and can change without notice.
    ats_id format: "tenant|shard|site", e.g. "acme|wd5|External". config: {"max_pages": 25, "fetch_details": false}."""
    provider = "workday"

    def _parts(self):
        try:
            tenant, shard, site = self.ats_id.split("|")
        except ValueError:
            from ..services.http import SourceError
            raise SourceError("config", 'Workday ats_id must look like "tenant|shard|site"')
        return tenant, shard, site, f"https://{tenant}.{shard}.myworkdayjobs.com"

    async def fetch_jobs(self, query=None):
        tenant, shard, site, base = self._parts()
        api = f"{base}/wday/cxs/{tenant}/{site}"
        max_pages, out, offset = int(self.config.get("max_pages", 25)), [], 0
        for _ in range(max_pages):
            data = await self._post(f"{api}/jobs", {"appliedFacets": {}, "limit": PAGE, "offset": offset,
                                                    "searchText": (query or {}).get("text", "")})
            posts = data.get("jobPostings") or []
            for p in posts:
                path = p.get("externalPath")
                if not path or not p.get("title"):
                    continue
                desc = ""
                if self.config.get("fetch_details"):
                    info = (await self._get(f"{api}{path}")).get("jobPostingInfo") or {}
                    desc = plain_text(info.get("jobDescription", ""))
                out.append(RawJob(external_id=path.rsplit("_", 1)[-1] if "_" in path else path, title=p["title"].strip(),
                                  company=self.company, url=f"{base}/{site}{path}", location=p.get("locationsText") or "",
                                  description=desc))
            offset += PAGE
            if len(posts) < PAGE or offset >= int(data.get("total") or 0):
                break
        return out
