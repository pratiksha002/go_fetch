from matching_engine import evaluate_eligibility, rank_opportunities, extract_skills

JOB = {"title": "ML Engineer", "type": "Job", "mode": "On-site", "country": "India", "city": "Pune",
       "description": "Deploy models to production. Model deployment with Docker.", "skills": ["Python", "Docker", "Machine Learning"],
       "grad_years": [2026, 2027], "min_experience": None}
ALICE = {"skills": [{"name": n, "origin": "stated"} for n in ("Python", "FastAPI", "Docker", "Machine Learning")],
         "projects": [{"title": "Churn API", "description": "ML prediction service", "tech": ["Python", "FastAPI"]}],
         "grad_year": 2027, "degree": "B.Sc", "specialization": "Data Science", "country": "India"}
BOB = {"skills": [{"name": "Figma", "origin": "stated"}], "projects": [], "grad_year": 2020, "degree": "BA", "country": "India"}


def test_skill_boundaries():
    assert extract_skills("I know Java and JavaScript") == ["Java", "JavaScript"]
    assert "Java" not in extract_skills("only javascript here")


def test_eligible_not_eligible_and_unknown():
    assert evaluate_eligibility(ALICE, JOB)["status"] == "eligible"
    assert evaluate_eligibility(BOB, JOB)["status"] == "not_eligible"
    blank = evaluate_eligibility({}, JOB)
    assert blank["status"] == "requires_verification" and blank["unknowns"]   # unknown is never a pass


def test_rankings_differ_and_explain():
    a, b = rank_opportunities(ALICE, {}, [JOB])[0], rank_opportunities(BOB, {}, [JOB])[0]
    assert a["score"] > b["score"]
    assert "Machine Learning" in a["matching_skills"] and "Machine Learning" in b["missing_skills"]
    assert "ML model deployment" in a["inferred_concepts"]    # FastAPI + Docker + ML implies deployment work


def test_preferences_move_location_score():
    prefs = {"modes": ["Remote"]}
    assert rank_opportunities(ALICE, prefs, [JOB])[0]["components"]["L"] < rank_opportunities(ALICE, {}, [JOB])[0]["components"]["L"]
