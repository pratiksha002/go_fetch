from defusedxml import ElementTree as ET

from .base import BaseJobSource, RawJob, parse_dt, plain_text
from .registry import register


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


@register
class TeamtailorAdapter(BaseJobSource):
    """Teamtailor career-site RSS feed (<slug>.teamtailor.com/jobs.rss). The feed's `tt:` fields are read by
    local name and tolerantly, because only the general field list is documented. Verify with a real board."""
    provider = "teamtailor"

    async def fetch_jobs(self, query=None):
        xml = await self._get(f"https://{self.ats_id}.teamtailor.com/jobs.rss", text=True)
        try:
            root = ET.fromstring(xml)
        except ET.ParseError:
            from ..services.http import SourceError
            raise SourceError("parse", "Teamtailor feed was not valid XML")
        out = []
        for item in root.iter("item"):
            f, places = {}, []
            for el in item:
                name = _local(el.tag)
                if name == "locations":
                    for loc in el:
                        bits = {_local(c.tag): (c.text or "").strip() for c in loc}
                        places.append(", ".join(b for b in (bits.get("city") or bits.get("name"), bits.get("country")) if b))
                elif name not in f:
                    f[name] = (el.text or "").strip()
            remote = next((v for k, v in f.items() if "remote" in k), "").lower()
            work = "remote" if remote in ("fully", "remote", "fully_remote") else "hybrid" if remote == "hybrid" else ""
            url, title = f.get("link", ""), f.get("title", "")
            if not url or not title:
                continue
            out.append(RawJob(external_id=f.get("guid") or url, title=title, company=self.company, url=url,
                              location=" / ".join(p for p in places if p), description=plain_text(f.get("description", "")),
                              remote_flag=True if work == "remote" else None, published_at=parse_dt(f.get("pubdate")),
                              extra={"workplace": work, "department": f.get("department")}))
        return out
