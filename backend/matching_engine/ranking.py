"""M = 0.35K + 0.20R + 0.15P + 0.15E + 0.15L, each component scaled to 0-100."""
import re

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .eligibility import evaluate_eligibility
from .taxonomy import CONCEPTS

W = {"K": 0.35, "R": 0.20, "P": 0.15, "E": 0.15, "L": 0.15}
STEM = ("computer", "data", "software", "engineer", "information", "statistics", "mathematics", "ai", "science")


def _job_text(j):
    return f"{j.get('title', '')} {j.get('description', '')} {' '.join(j.get('skills', []))}"


def _profile_text(p):
    proj = " ".join(f"{x.get('title', '')} {x.get('description', '')} {' '.join(x.get('tech', []))}" for x in p.get("projects", []))
    return f"{' '.join(s['name'] for s in p.get('skills', []))} {proj} {' '.join(p.get('roles', []))}"


def _sims(corpus: list[str], queries: list[str]):
    """TF-IDF cosine. Swap for Sentence Transformers + pgvector without touching callers."""
    texts = [t or " " for t in corpus + queries]
    try:
        m = TfidfVectorizer(stop_words="english", ngram_range=(1, 2)).fit_transform(texts)
    except ValueError:
        return [[0.0] * len(corpus) for _ in queries]
    n = len(corpus)
    return [list(cosine_similarity(m[n + i], m[:n])[0]) for i in range(len(queries))]


def _cos(a, b) -> float:
    na, nb = sum(x * x for x in a) ** .5, sum(x * x for x in b) ** .5
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def _cal(sim: float) -> float:
    """Map MiniLM-style cosine similarity (unrelated ~0.1, strongly related ~0.6) to 0-1."""
    return max(0.0, min(1.0, (sim - 0.1) / 0.5))


def _concepts(skills: set[str], job: dict):
    text = _job_text(job).lower()
    return [c for c, support, trig in CONCEPTS if any(t in text for t in trig) and len(skills & support) >= 2]


def _loc_score(prefs: dict, job: dict):
    s, notes = [], []
    modes = prefs.get("modes") or []
    if modes and job.get("mode"):
        s.append(100 if job["mode"] in modes else 20)
        if job["mode"] not in modes:
            notes.append(f"{job['mode']} work is outside your preferred modes.")
    ctry = prefs.get("countries") or []
    if ctry and job.get("country") and job.get("mode") != "Remote":
        s.append(100 if job["country"] in ctry else 15)
        if job["country"] not in ctry:
            notes.append(f"Based in {job['country']}, outside your preferred countries.")
    types = prefs.get("types") or []
    if types:
        s.append(100 if job["type"] in types else 30)
        if job["type"] not in types:
            notes.append(f"{job['type']} is not one of your preferred opportunity types.")
    ms = prefs.get("min_stipend") or 0
    if ms and job.get("pay_monthly") is not None:
        s.append(100 if job["pay_monthly"] >= ms else 25)
        if job["pay_monthly"] < ms:
            notes.append("Pay is below your minimum.")
    elif ms:
        notes.append("Pay is not listed, so it can't be checked against your minimum.")
    return (sum(s) / len(s) if s else 50.0), notes


def rank_opportunities(profile: dict, prefs: dict, jobs: list[dict], embedder=None) -> list[dict]:
    if not jobs:
        return []
    roles = " ".join(prefs.get("roles") or profile.get("roles") or [])
    proj = " ".join(f"{x.get('title', '')} {x.get('description', '')} {' '.join(x.get('tech', []))}" for x in profile.get("projects", []))
    queries = [_profile_text(profile), roles, proj]
    if embedder is not None and all(j.get("embedding") for j in jobs):
        qv = embedder.encode([q or " " for q in queries])
        raw = [[_cos(q, j["embedding"]) for j in jobs] for q in qv]
        sk, rl, pj = ([_cal(s) for s in r] for r in raw)          # sentence embeddings
    else:
        sk, rl, pj = ([min(1.0, s * k) for s in r] for r, k in zip(_sims([_job_text(j) for j in jobs], queries), (3, 4, 3.5)))
    return [_score(profile, prefs, j, sk[i], rl[i], pj[i], bool(roles.strip())) for i, j in enumerate(jobs)]


def score_opportunity(profile: dict, prefs: dict, job: dict, embedder=None) -> dict:
    return rank_opportunities(profile, prefs, [job], embedder)[0]


def _score(profile, prefs, job, sk_str, role_str, proj_str, has_roles):
    mine = {s["name"] for s in profile.get("skills", [])}
    req = list(job.get("skills") or [])
    matched = [s for s in req if s in mine]
    missing = [s for s in req if s not in mine]
    concepts = _concepts(mine, job)
    overlap = len(matched) / len(req) if req else None
    K = (0.65 * overlap + 0.2 * min(1, len(concepts)) + 0.15 * sk_str) * 100 if overlap is not None else sk_str * 100
    R = role_str * 100 if has_roles else 50.0
    P = proj_str * 100
    deg = f"{profile.get('degree', '')} {profile.get('specialization', '')}".lower().strip()
    E = 50.0 if not deg else (85.0 if any(k in deg for k in STEM) else 55.0)
    L, concerns = _loc_score(prefs, job)
    M = W["K"] * K + W["R"] * R + W["P"] * P + W["E"] * E + W["L"] * L

    elig = evaluate_eligibility(profile, job)
    jt = set(req)
    rel = [x["title"] for x in profile.get("projects", []) if jt & set(x.get("tech", []))][:3]
    why = []
    if matched:
        why.append(f"You already list {len(matched)} of {len(req)} required skills ({', '.join(matched[:4])}).")
    for c in concepts:
        why.append(f"Your skills point to {c}, which this role asks for.")
    if rel:
        why.append(f"Relevant projects: {', '.join(rel)}.")
    if not why:
        why.append("Little overlap found between your profile and this listing.")
    concerns += [f"Missing: {', '.join(missing[:5])}."] if missing else []
    concerns += elig["unknowns"] + ([r for r in elig["reasons"] if elig["status"] == "not_eligible"])
    if elig["status"] == "not_eligible":
        rec = "Probably not a fit: an explicit requirement is not met."
    elif M >= 70 and elig["status"] in ("eligible", "potentially_eligible"):
        rec = "Strong match. Worth applying after confirming the details on the official page."
    elif M >= 45:
        rec = "Reasonable match. Review the missing skills before applying."
    else:
        rec = "Weak match based on the information available."
    return {"score": round(M), "components": {"K": round(K), "R": round(R), "P": round(P), "E": round(E), "L": round(L)},
            "eligibility": elig, "matching_skills": matched, "missing_skills": missing, "relevant_projects": rel,
            "inferred_concepts": concepts, "explanation": " ".join(why), "concerns": concerns, "recommendation": rec}
