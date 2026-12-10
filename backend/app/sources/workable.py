from .base import BaseJobSource, RawJob, parse_dt, plain_text
from .registry import register


def _location(j: dict) -> str:
    loc = j.get("location") or {}
    if loc.get("location_str"):
        return loc["location_str"].strip()
    parts = []
    for e in j.get("locations") or []:
        bits = [(e.get("city") or "").strip(), (e.get("region") or e.get("state_code") or "").strip(),
                (e.get("country_name") or e.get("country") or "").strip()]
        parts.append(", ".join(b for b in bits if b))
    return " / ".join(p for p in parts if p)


@register
class WorkableAdapter(BaseJobSource):
    """Workable's public, keyless job widget feed. ats_id = account slug (apply.workable.com/<slug>).
    Note: Workable's robots.txt asks that its data not be used to train AI models."""
    provider = "workable"

    async def fetch_jobs(self, query=None):
        data = await self._get(f"https://apply.workable.com/api/v1/widget/accounts/{self.ats_id}?details=true")
        out = []
        for j in data.get("jobs", []):
            url = j.get("url") or j.get("shortlink")
            published = (j.get("published_on") or "").strip()
            if not j.get("title") or not url:
                continue
            if not published and j.get("state") not in (None, "", "published"):
                continue                      # public feeds reuse `state` for the region name; published_on is the signal
            loc = j.get("location") or {}
            remote = bool(loc.get("telecommuting")) or (loc.get("workplace_type") or "").lower() == "remote" or \
                any(e.get("telecommuting") for e in j.get("locations") or [])
            out.append(RawJob(external_id=str(j.get("id") or j.get("shortcode")), title=j["title"].strip(),
                              company=self.company, url=url, location=_location(j),
                              description=plain_text(f"{j.get('description') or ''} {j.get('full_description') or ''}"),
                              employment_type=j.get("employment_type") or "", remote_flag=True if remote else None,
                              published_at=parse_dt(j.get("created_at") or published),
                              extra={"workplace": (loc.get("workplace_type") or "").lower()}))
        return out
