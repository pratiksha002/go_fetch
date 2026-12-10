from .base import BaseJobSource, RawJob, parse_dt, plain_text
from .registry import register


@register
class RecruiteeAdapter(BaseJobSource):
    """Recruitee Careers Site API (public, keyless). ats_id = subdomain (<slug>.recruitee.com)."""
    provider = "recruitee"

    async def fetch_jobs(self, query=None):
        data = await self._get(f"https://{self.ats_id}.recruitee.com/api/offers/")
        out = []
        for j in data.get("offers", []):
            if j.get("status") not in (None, "published"):
                continue
            url = j.get("careers_url") or j.get("careers_apply_url")
            title = j.get("title") or j.get("position")
            if not title or not url:
                continue
            loc = j.get("location") or ", ".join(x for x in (j.get("city"), j.get("country")) if x and x != "remote")
            work = "remote" if j.get("remote") else "hybrid" if j.get("hybrid") else "onsite" if j.get("on_site") else ""
            out.append(RawJob(external_id=str(j.get("id") or j.get("slug")), title=title.strip(), company=self.company, url=url,
                              location=loc or "", employment_type=j.get("employment_type_code") or "",
                              description=plain_text(f"{j.get('description') or ''} {j.get('requirements') or ''}"),
                              remote_flag=True if work == "remote" else None, published_at=parse_dt(j.get("published_at")),
                              extra={"workplace": work, "country": j.get("country_code")}))
        return out
