import re
from difflib import SequenceMatcher
from urllib.parse import urlsplit

from matching_engine.taxonomy import extract_skills

COUNTRIES = {"india": "India", "united states": "United States", "usa": "United States", "us": "United States",
             "united kingdom": "United Kingdom", "uk": "United Kingdom", "canada": "Canada", "germany": "Germany",
             "singapore": "Singapore"}


ISO = {"IN": "India", "US": "United States", "GB": "United Kingdom", "CA": "Canada", "DE": "Germany", "SG": "Singapore"}


def norm_company(name: str) -> str:
    return re.sub(r"\b(pvt|ltd|inc|llc|limited|private|corp|technologies)\b\.?", "", name.lower()).strip(" ,.")


def norm_title(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+# ]", " ", t.lower())).strip()


def canonical_url(url: str) -> str:
    p = urlsplit(url or "")
    return f"{p.netloc.lower()}{p.path.rstrip('/')}" if p.netloc else ""


def titles_similar(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 6:
        return False
    return SequenceMatcher(None, norm_title(a), norm_title(b)).ratio() >= 0.93


def normalize(raw, ats: str) -> dict:
    text = f"{raw.title} {raw.employment_type}".lower()
    kind = "Internship" if "intern" in text else "Hackathon" if "hackathon" in text else "Job"
    loc = raw.location or ""
    low = f"{loc} {raw.title}".lower()
    wp = (raw.extra.get("workplace") or "").lower()
    if raw.remote_flag or "remote" in low or wp == "remote":
        mode = "Remote"
    elif "hybrid" in low or wp == "hybrid":
        mode = "Hybrid"
    else:
        mode = "On-site" if (loc or wp == "onsite") else None
    parts = [p.strip() for p in re.split(r"[,;/|]", re.sub(r"(?i)remote|hybrid|on-?site", "", loc)) if p.strip()]
    country = next((COUNTRIES[p.lower()] for p in reversed(parts) if p.lower() in COUNTRIES), None) \
        or ISO.get((raw.extra.get("country") or "").upper())
    city = next((p for p in parts if p.lower() not in COUNTRIES), None)
    desc = raw.description or ""
    years = sorted({int(y) for y in re.findall(r"(?:class of|graduat\w+(?: in| by)?|batch of)\s*(20\d\d)", desc, re.I)})
    exp = re.findall(r"(\d+)\+?\s*(?:or more\s*)?years", desc, re.I)
    return {
        "canonical_key": f"{norm_company(raw.company)}:{ats}:{raw.external_id}",
        "company": raw.company, "title": raw.title.strip(), "type": kind, "mode": mode, "city": city, "country": country,
        "description": desc, "skills": extract_skills(f"{raw.title} {desc}"),
        "grad_years": years or None, "min_experience": float(min(map(int, exp))) if exp and kind == "Job" else None,
        "published_at": raw.published_at, "apply_url": raw.url,
    }


def opp_dict(o, with_vec: bool = False) -> dict:
    """Plain dict view of an Opportunity row, used by the matching engine and the API."""
    return {"id": o.id, "title": o.title, "company": o.company, "type": o.type, "mode": o.mode, "city": o.city,
            "country": o.country, "pay_monthly": o.pay_monthly, "currency": o.currency, "description": o.description,
            "skills": o.skills or [], "grad_years": o.grad_years, "min_experience": o.min_experience,
            "degree_required": o.degree_required, "duration": o.duration,
            "deadline": o.deadline.isoformat() if o.deadline else None,
            "published_at": o.published_at.isoformat() if o.published_at else None,
            "apply_url": o.apply_url, "source_name": o.source_name, "status": o.status, "is_sample": o.is_sample,
            "first_seen": o.first_seen.isoformat() if o.first_seen else None,
            "last_verified": o.last_verified.isoformat() if o.last_verified else None,
            **({"embedding": o.embedding} if with_vec else {})}
