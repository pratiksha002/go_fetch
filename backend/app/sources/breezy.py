from .base import BaseJobSource, RawJob, parse_dt
from .registry import register


@register
class BreezyAdapter(BaseJobSource):
    """Breezy HR public feed (<slug>.breezy.hr/json). The list has no descriptions, so skill extraction
    relies on the title until a detail fetch is added."""
    provider = "breezy"

    async def fetch_jobs(self, query=None):
        data = await self._get(f"https://{self.ats_id}.breezy.hr/json")
        out = []
        for j in data if isinstance(data, list) else []:
            title, url = j.get("name"), j.get("url")
            if not title or not url:
                continue
            loc = j.get("location") or {}
            country = (loc.get("country") or {}).get("name") if isinstance(loc.get("country"), dict) else loc.get("country")
            label = loc.get("name") or ", ".join(x for x in (loc.get("city"), country) if x)
            out.append(RawJob(external_id=str(j.get("id") or j.get("friendly_id") or url), title=title.strip(),
                              company=self.company, url=url, location=label or "",
                              employment_type=((j.get("type") or {}).get("name") or "") if isinstance(j.get("type"), dict) else "",
                              remote_flag=True if loc.get("is_remote") else None, published_at=parse_dt(j.get("published_date")),
                              extra={"department": j.get("department")}))
        return out
