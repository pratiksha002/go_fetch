"""Re-reads stored listings with the current analysis, and reports how complete the data is."""
import logging
import re
from collections import Counter

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from matching_engine.jobinfo import ANALYSIS_VERSION, enrich
from matching_engine.taxonomy import extract_skills

from ..models import Opportunity

log = logging.getLogger("gofetch.analysis")


def reanalyze(db: Session, only_outdated: bool = True, batch: int = 500) -> dict:
    """Applies the current analysis to listings already stored (no network). Vectors are kept: the text did not change."""
    done = changed = last = 0
    while True:
        q = select(Opportunity).where(Opportunity.id > last).order_by(Opportunity.id).limit(batch)
        if only_outdated:
            q = q.where(or_(Opportunity.analysis_version.is_(None), Opportunity.analysis_version < ANALYSIS_VERSION))
        rows = db.scalars(q).all()
        if not rows:
            break
        for o in rows:
            info = enrich(o.title, o.description or "", o.employment_type or "")
            before = (o.skills, o.preferred_skills, o.level)
            o.skills, o.preferred_skills = info["skills"], info["preferred_skills"] or None
            if o.type == "Job" and info["internship_hint"]:
                o.type = "Internship"
            o.min_experience = info["min_experience"] if o.type == "Job" else None
            o.grad_years, o.degree_required = info["grad_years"], info["degree_required"]
            o.level, o.employment_type = info["level"], info["employment_type"] or o.employment_type
            o.analysis_version = ANALYSIS_VERSION
            changed += before != (o.skills, o.preferred_skills, o.level)
            last = o.id
        done += len(rows)
        db.commit()
    if done:
        log.info("re-analysed %d listings (%d changed)", done, changed)
    return {"analysed": done, "changed": changed}


def quality_report(db: Session) -> dict:
    rows = db.execute(select(Opportunity.skills, Opportunity.preferred_skills, Opportunity.min_experience, Opportunity.grad_years,
                             Opportunity.degree_required, Opportunity.level, Opportunity.employment_type, Opportunity.type,
                             func.length(Opportunity.description)).where(Opportunity.status == "open")).all()
    n = len(rows)
    pct = lambda c: round(100 * c / n) if n else 0
    sk = [len(r[0] or []) for r in rows]
    out = {"total": n,
           "with_skills": sum(1 for x in sk if x), "with_3plus_skills": sum(1 for x in sk if x >= 3),
           "with_nice_to_have": sum(1 for r in rows if r[1]), "with_experience": sum(1 for r in rows if r[2] is not None),
           "with_grad_years": sum(1 for r in rows if r[3]), "with_degree": sum(1 for r in rows if r[4]),
           "with_level": sum(1 for r in rows if r[5]), "short_or_missing_description": sum(1 for r in rows if (r[8] or 0) < 200),
           "by_level": dict(Counter(r[5] or "unknown" for r in rows)), "by_employment": dict(Counter(r[6] or "unknown" for r in rows)),
           "by_type": dict(Counter(r[7] for r in rows)), "analysis_version": ANALYSIS_VERSION}
    out["percent"] = {k: pct(out[k]) for k in ("with_skills", "with_3plus_skills", "with_nice_to_have", "with_experience", "with_grad_years", "with_degree", "with_level")}
    return out


_CUE = re.compile(r"(?:experience (?:with|in|using)|proficien\w+ (?:in|with)|knowledge of|familiar\w* with|skills? in|expertise in|such as|including|e\.g\.,?)\s+([^.\n;:]{3,160})", re.I)
_STOP = {"experience", "knowledge", "strong", "good", "excellent", "the", "our", "a", "an", "other", "similar", "related", "relevant", "tools", "technologies",
         "systems", "using", "working", "years", "more", "etc", "or", "and", "of", "to", "in", "with", "as", "is", "are", "you", "we", "your", "their", "any",
         "all", "new", "one", "both", "such", "including", "like", "especially", "particularly", "ability", "understanding", "skills", "development", "teams", "team"}


def skill_candidates(db: Session, sample: int = 3000, top: int = 25, min_count: int = 3) -> list[dict]:
    """Terms that follow phrases like 'experience with' or 'such as' but are not in the skill list yet: suggestions to add."""
    counts: Counter = Counter()
    for (d,) in db.execute(select(Opportunity.description).where(Opportunity.status == "open").order_by(Opportunity.id.desc()).limit(sample)):
        seen = set()
        for m in _CUE.finditer(d or ""):
            for part in re.split(r",|/|\band\b|\bor\b|&|\(|\)", m.group(1)):
                term = re.sub(r"^[^A-Za-z0-9+#.]+|[^A-Za-z0-9+#.]+$", "", part.strip())
                words = term.split()
                if not (1 <= len(words) <= 3 and 2 <= len(term) <= 30) or term.lower() in _STOP or words[0].lower() in _STOP:
                    continue
                if extract_skills(term) or not re.search(r"[A-Za-z]", term):
                    continue
                seen.add(term if term[:1].isupper() or any(c.isupper() for c in term) else term.lower())
        counts.update(seen)
    return [{"term": t, "count": c} for t, c in counts.most_common(top) if c >= min_count]
