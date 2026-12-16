import pytest

from app.database import SessionLocal
from app.models import Opportunity
from app.services.analysis import quality_report, reanalyze, skill_candidates
from app.services.normalize import normalize
from app.sources.base import RawJob, plain_text
from matching_engine import evaluate_eligibility, rank_opportunities
from matching_engine.jobinfo import (degree_level, detect_employment, detect_level, enrich, internship_hint, parse_degree_requirements,
                                     parse_experience, parse_grad_years, split_skills)
from matching_engine.taxonomy import TAXONOMY, extract_skills, normalize_skill
from .conftest import signup


@pytest.mark.parametrize("text,expected", [
    ("Python, Java and JavaScript", ["Python", "Java", "JavaScript"]),
    ("Only javascript here", ["JavaScript"]),
    ("We use C++, C#, .NET and Node.js", ["C++", "C#", ".NET", "Node.js"]),
    ("Go to market strategy and a go-getter", []),                      # the word "go" is not the language
    ("We excel in a fast-paced team", []),                              # the verb is not Excel
    ("Proficient in Excel and Power BI", ["Excel", "Power BI"]),
    ("GitHub Actions and Git", ["GitHub Actions", "Git"]),              # longest phrase first
    ("scikit-learn/PyTorch, ML/AI", ["scikit-learn", "PyTorch", "Machine Learning", "Artificial Intelligence"]),
    ("Experience with PostgreSQL and a bit of Golang", ["PostgreSQL", "Go"]),
    ("Natural language processing with large language models", ["NLP", "LLMs"]),
])
def test_skill_extraction(text, expected):
    assert extract_skills(text) == expected


def test_vocabulary_size_and_user_skill_normalising():
    assert len(TAXONOMY) >= 190
    assert normalize_skill("sklearn") == "scikit-learn" and normalize_skill("postgres") == "PostgreSQL" and normalize_skill("MyOwnTool") == "MyOwnTool"


DESC = """About us
We are a fintech with 12 years of experience in lending. We love Kubernetes.

What you'll do:
- Build APIs with Python and FastAPI

Requirements:
- 2-4 years of experience with PostgreSQL
- Bachelor's degree in Computer Science or related field

Nice to have:
- Experience with Terraform and AWS
- Master's degree
Open to 2025/2026 batch graduates.
"""


def test_required_vs_nice_to_have_and_company_claims_ignored():
    req, pref = split_skills(DESC)
    assert req == ["Python", "FastAPI", "PostgreSQL"] and pref == ["Terraform", "AWS"]        # Kubernetes sits under "About us"
    e = enrich("Backend Engineer", DESC, "Full-time")
    assert e["min_experience"] == 2.0 and e["degree_required"] == ["bachelor"] and e["grad_years"] == [2025, 2026]
    assert e["level"] == "mid" and e["employment_type"] == "full_time"


def test_inline_cues_and_flat_text():
    req, pref = split_skills("You know Python and SQL. Knowing Docker is a plus. Bonus: Kubernetes.")
    assert req == ["Python", "SQL"] and pref == ["Docker", "Kubernetes"]


@pytest.mark.parametrize("text,expected", [
    ("5+ years of relevant experience", 5.0), ("Freshers welcome", 0.0), ("founded 10 years ago", None),
    ("3 to 5 years' experience in data", 3.0), ("Experience: minimum 2 years", 2.0), ("We have 15 years of experience in the market", None)])
def test_experience(text, expected):
    assert parse_experience(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("2025 batch", [2025]), ("graduating in 2026", [2026]), ("Class of 2027, 2028", [2027, 2028]),
    ("passing out 2025 to 2027", [2025, 2026, 2027]), ("founded in 1999", None)])
def test_grad_years(text, expected):
    assert parse_grad_years(text) == expected


def test_degrees():
    assert [degree_level(t) for t in ("B.Sc Data Science", "M.Tech", "MBA", "BCA", "PhD", "")] == [1, 2, 2, 1, 3, None]
    assert parse_degree_requirements("A Master's degree is required.") == ["master"]
    assert parse_degree_requirements("Bachelor's degree or equivalent experience") is None       # open to equivalent experience
    assert parse_degree_requirements("PhD preferred") is None and parse_degree_requirements("Currently pursuing a Bachelor's degree") is None


def test_level_employment_and_internship_hint():
    assert detect_level("Senior Data Engineer", "", None) == "senior" and detect_level("Data Analyst Intern", "", None) == "intern"
    assert detect_level("Engineering Manager", "", None) == "lead" and detect_level("Analyst", "", 2) == "mid" and detect_level("Analyst", "", None) is None
    assert detect_employment("Dev", "Part-time", "") == "part_time" and detect_employment("Dev", "Contract", "") == "contract"
    assert internship_hint("Software Role", "This internship offers a stipend. Interns will learn.") is True
    assert internship_hint("Senior Engineer", "Mentor our interns and interns will rotate.") is False


def test_html_keeps_headings_and_bullets_so_sections_survive():
    html = "&lt;h3&gt;Requirements&lt;/h3&gt;&lt;ul&gt;&lt;li&gt;Python&lt;/li&gt;&lt;li&gt;SQL&lt;/li&gt;&lt;/ul&gt;&lt;h3&gt;Nice to have&lt;/h3&gt;&lt;ul&gt;&lt;li&gt;Docker&lt;/li&gt;&lt;/ul&gt;"
    t = plain_text(html)
    assert "Requirements\n" in t and "- Python" in t
    assert split_skills(t) == (["Python", "SQL"], ["Docker"])


def test_normalize_uses_the_analysis_for_titles_without_intern():
    raw = RawJob(external_id="1", title="Software Role", company="Acme", url="https://a/1", location="Pune, India",
                 description="This internship offers a stipend of 20000. Interns will work with Python and SQL.")
    n = normalize(raw, "greenhouse")
    assert n["type"] == "Internship" and set(n["skills"]) == {"Python", "SQL"} and n["analysis_version"] >= 2


# ---------- eligibility ----------
def test_degree_rules_are_by_level_not_by_keyword():
    job = {"type": "Job", "degree_required": ["bachelor"]}
    assert evaluate_eligibility({"degree": "B.Sc", "specialization": "Data Science", "grad_year": 2020}, job)["status"] == "eligible"
    assert evaluate_eligibility({"degree": "M.Tech", "grad_year": 2020}, job)["status"] == "eligible"                       # higher level qualifies
    assert evaluate_eligibility({"degree": "Diploma", "grad_year": 2020}, job)["status"] == "requires_verification"          # unreadable degree: unknown
    assert evaluate_eligibility({"degree": "B.Sc", "grad_year": 2020}, {"type": "Job", "degree_required": ["master"]})["status"] == "not_eligible"
    future = evaluate_eligibility({"degree": "B.Sc", "grad_year": 2099}, job)                                               # not graduated yet
    assert future["status"] == "requires_verification" and "graduate in 2099" in future["unknowns"][0]
    assert evaluate_eligibility({"degree": "B.Sc", "grad_year": 2099}, {"type": "Internship", "degree_required": ["master"]})["status"] == "eligible"


# ---------- ranking ----------
P = {"skills": [{"name": n, "origin": "stated"} for n in ("Python", "SQL", "PyTorch")], "projects": []}


def _rank(job):
    base = {"title": "Dev", "type": "Job", "mode": "Remote", "description": "", "skills": [], "preferred_skills": []}
    return rank_opportunities(P, {}, [{**base, **job}])[0]


def test_nice_to_have_counts_less_than_required():
    must = _rank({"skills": ["Python", "Terraform"]})                               # Terraform required and missing
    nice = _rank({"skills": ["Python"], "preferred_skills": ["Terraform"]})        # Terraform only nice to have
    assert nice["score"] > must["score"] and must["missing_skills"] == ["Terraform"] and nice["preferred_missing"] == ["Terraform"]
    assert any("Nice to have" in c for c in nice["concerns"])


def test_related_skill_earns_partial_credit():
    exact = _rank({"skills": ["PyTorch"]})
    related = _rank({"skills": ["TensorFlow"]})
    none = _rank({"skills": ["Terraform"]})
    assert exact["score"] > related["score"] > none["score"]
    assert related["related_skills"] == ["TensorFlow (you know PyTorch)"] and related["missing_skills"] == []


def test_postgres_job_is_partial_for_sql_user_and_senior_flagged():
    r = _rank({"skills": ["PostgreSQL"], "level": "senior"})
    assert r["related_skills"] == ["PostgreSQL (you know SQL)"] and "This is a senior-level role." in r["concerns"]


# ---------- stored listings, reanalysis and the quality report ----------
def _add(db, **kw):
    base = dict(company="Acme", type="Job", status="open", skills=[], canonical_key=kw.get("title", "t"))
    base.update(kw)
    db.add(Opportunity(**base))


def test_reanalyze_upgrades_old_rows_and_report_counts(client):
    with SessionLocal() as db:
        pad = "\nMore detail about the role and the team. " * 8
        _add(db, title="Data Engineer", description="Requirements:\n- 3 years of experience with Python and PostgreSQL\n- Bachelor's degree\nNice to have:\n- Docker\n2026 batch" + pad)
        _add(db, title="Programme", description="This internship has a stipend. Interns will use Excel." + pad)
        _add(db, title="Thin", description="short")
        db.commit()
        rep = reanalyze(db)
        assert rep["analysed"] == 3 and reanalyze(db)["analysed"] == 0              # runs once per analysis version
        a, b, c = (db.query(Opportunity).filter_by(title=t).one() for t in ("Data Engineer", "Programme", "Thin"))
        assert a.skills == ["Python", "PostgreSQL"] and a.preferred_skills == ["Docker"] and a.min_experience == 3.0 and a.degree_required == ["bachelor"] and a.grad_years == [2026]
        assert b.type == "Internship" and b.min_experience is None
        q = quality_report(db)
        assert q["total"] == 3 and q["with_skills"] == 2 and q["with_nice_to_have"] == 1 and q["with_experience"] == 1 and q["short_or_missing_description"] == 1
        assert q["percent"]["with_skills"] == 67 and q["by_type"] == {"Job": 2, "Internship": 1}


def test_skill_suggestions_and_admin_endpoints(client):
    with SessionLocal() as db:
        for i in range(4):
            _add(db, title=f"Dev {i}", canonical_key=f"d{i}", description="Experience with Snowpark, Python and Great Expectations. Knowledge of Snowpark.")
        db.commit()
    adm = signup(client, "admin@example.com")
    q = client.get("/api/admin/quality", headers=adm).json()
    terms = {s["term"]: s["count"] for s in q["suggested_skills"]}
    assert terms.get("Snowpark") == 4 and "Python" not in terms                    # known skills are not suggested
    assert client.post("/api/admin/reanalyze", headers=adm).json()["analysed"] == 4
    assert client.get("/api/admin/quality", headers=signup(client, "u@example.com")).status_code == 403
