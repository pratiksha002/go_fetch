from datetime import datetime

from .base import RawJob, SourceAdapter


class AshbyAdapter(SourceAdapter):
    name = "ashby"

    def collect(self):
        data = self._fetch(f"https://api.ashbyhq.com/posting-api/job-board/{self.ats_id}")
        out = []
        for j in data.get("jobs", []):
            if j.get("isListed") is False:
                continue
            pub = j.get("publishedAt")
            try:
                pub = datetime.fromisoformat(pub.replace("Z", "+00:00")) if pub else None
            except ValueError:
                pub = None
            out.append(RawJob(external_id=str(j.get("id", j.get("jobUrl", ""))), title=j.get("title", ""), company=self.company,
                              url=j.get("applyUrl") or j.get("jobUrl", ""), location=j.get("location") or "",
                              description=j.get("descriptionPlain", ""), employment_type=j.get("employmentType") or "",
                              remote_flag=j.get("isRemote"), published_at=pub))
        return out
