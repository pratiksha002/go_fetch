from ..config import settings
from ..services.http import SourceError
from .base import BaseJobSource, RawJob, parse_dt, plain_text
from .registry import register


@register
class AdzunaAdapter(BaseJobSource):
    """Adzuna search API (country-specific, e.g. "in" for India). Needs ADZUNA_APP_ID/ADZUNA_APP_KEY and
    ADZUNA_TERMS_ACCEPTED=true: Adzuna's terms allow publishing its listings with attribution, but any use in a
    product that generates revenue or leads requires a licence. Descriptions are snippets, not full postings.
    config: {"country": "in", "what": "intern", "where": "", "max_days_old": 14, "pages": 3, "results_per_page": 50}"""
    provider = "adzuna"
    source_type = "query"

    async def fetch_jobs(self, query=None):
        if not (settings.adzuna_app_id and settings.adzuna_app_key):
            raise SourceError("config", "ADZUNA_APP_ID / ADZUNA_APP_KEY are not set")
        if not settings.adzuna_terms_accepted:
            raise SourceError("config", "Set ADZUNA_TERMS_ACCEPTED=true after confirming Adzuna's licence terms cover your use")
        c, out = self.config, []
        country = c.get("country", "in")
        for page in range(1, int(c.get("pages", 3)) + 1):
            params = {"app_id": settings.adzuna_app_id, "app_key": settings.adzuna_app_key, "content-type": "application/json",
                      "results_per_page": c.get("results_per_page", 50), "max_days_old": c.get("max_days_old", 14)}
            for k in ("what", "where", "what_or", "title_only", "category"):
                if c.get(k):
                    params[k] = c[k]
            data = await self._get(f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}", params=params)
            rows = data.get("results") or []
            for j in rows:
                if not j.get("title") or not j.get("redirect_url"):
                    continue
                out.append(RawJob(external_id=str(j.get("id")), title=plain_text(j["title"]),
                                  company=(j.get("company") or {}).get("display_name") or "Unknown", url=j["redirect_url"],
                                  location=(j.get("location") or {}).get("display_name") or "", description=plain_text(j.get("description", "")),
                                  employment_type=" ".join(x for x in (j.get("contract_time"), j.get("contract_type")) if x),
                                  published_at=parse_dt(j.get("created")), extra={"country": country, "origin": "adzuna"}))
            if len(rows) < int(c.get("results_per_page", 50)):
                break
        return out
