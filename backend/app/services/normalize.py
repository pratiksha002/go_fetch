import re

import pycountry
from difflib import SequenceMatcher
from urllib.parse import urlsplit

from matching_engine.jobinfo import enrich

COUNTRIES = {"india": "India", "united states": "United States", "usa": "United States", "us": "United States",
             "united kingdom": "United Kingdom", "uk": "United Kingdom", "canada": "Canada", "germany": "Germany",
             "singapore": "Singapore"}




def to_country(token: str) -> str | None:
    """Country name from a location token. Short tokens (US, CA, IN...) are ambiguous with US states, so only the
    explicit aliases above count for them; longer tokens are matched against the ISO 3166 country list."""
    t = token.strip()
    if not t:
        return None
    if t.lower() in COUNTRIES:
        return COUNTRIES[t.lower()]
    if len(t) <= 3:
        return None
    try:
        c = pycountry.countries.lookup(t)
    except LookupError:
        return None
    return getattr(c, "common_name", None) or c.name


def iso_country(code: str) -> str | None:
    c = pycountry.countries.get(alpha_2=(code or "").upper()) if len(code or "") == 2 else None
    return (getattr(c, "common_name", None) or c.name) if c else None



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
    country = next((c for p in reversed(parts) if (c := to_country(p))), None) or iso_country(raw.extra.get("country") or "")
    city = next((p for p in parts if not to_country(p)), None)
    desc = raw.description or ""
    info = enrich(raw.title, desc, raw.employment_type)
    if kind == "Job" and info["internship_hint"]:
        kind = "Internship"
    return {
        "canonical_key": f"{norm_company(raw.company)}:{ats}:{raw.external_id}",
        "company": raw.company, "title": raw.title.strip(), "type": kind, "mode": mode, "city": city, "country": country,
        "description": desc, "skills": info["skills"], "preferred_skills": info["preferred_skills"] or None,
        "grad_years": info["grad_years"], "min_experience": info["min_experience"] if kind == "Job" else None,
        "degree_required": info["degree_required"], "level": info["level"], "employment_type": info["employment_type"],
        "analysis_version": info["analysis_version"], "published_at": raw.published_at, "apply_url": raw.url,
    }


def opp_dict(o, with_vec: bool = False) -> dict:
    """Plain dict view of an Opportunity row, used by the matching engine and the API."""
    return {"id": o.id, "title": o.title, "company": o.company, "type": o.type, "mode": o.mode, "city": o.city,
            "country": o.country, "pay_monthly": o.pay_monthly, "currency": o.currency, "description": o.description,
            "skills": o.skills or [], "preferred_skills": o.preferred_skills or [], "level": o.level,
            "employment_type": o.employment_type, "grad_years": o.grad_years, "min_experience": o.min_experience,
            "degree_required": o.degree_required, "duration": o.duration,
            "deadline": o.deadline.isoformat() if o.deadline else None,
            "published_at": o.published_at.isoformat() if o.published_at else None,
            "apply_url": o.apply_url, "source_name": o.source_name,
            "attribution": {"label": "Adzuna", "url": "https://www.adzuna.in/", "note": "The Adzuna API"} if (o.source_name or "").lower() == "adzuna" else None, "status": o.status, "is_sample": o.is_sample,
            "first_seen": o.first_seen.isoformat() if o.first_seen else None,
            "last_verified": o.last_verified.isoformat() if o.last_verified else None,
            **({"embedding": o.embedding} if with_vec else {})}
