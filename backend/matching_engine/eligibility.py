"""Rule-based eligibility. Unknown information is never treated as a pass."""
from datetime import date

from .jobinfo import LEVELS, degree_level


def evaluate_eligibility(profile: dict, job: dict) -> dict:
    fails, unknowns, passes = [], [], []

    gy = job.get("grad_years")
    if gy:
        p = profile.get("grad_year")
        if p is None:
            unknowns.append(f"Open to graduates of {', '.join(map(str, gy))}; your graduation year is missing.")
        elif p in gy:
            passes.append("Graduation year fits.")
        else:
            fails.append(f"Open to {', '.join(map(str, gy))} graduates; you graduate in {p}.")

    me = job.get("min_experience")
    if me:
        p = profile.get("experience_years")
        if p is None:
            unknowns.append(f"Asks for {me:g}+ years of experience; yours is not on your profile.")
        elif p >= me:
            passes.append("Experience requirement met.")
        else:
            fails.append(f"Asks for {me:g}+ years of experience; you have {p:g}.")

    deg = job.get("degree_required")
    if deg and job.get("type") != "Internship":                 # internships are open to students
        need = min(LEVELS.get(d, 1) for d in deg)               # alternatives such as "Bachelor's or Master's": the lowest suffices
        have = degree_level(f"{profile.get('degree', '')} {profile.get('specialization', '')}")
        gy = profile.get("grad_year")
        if have is None:
            unknowns.append("A degree is required; add yours to your profile.")
        elif gy and gy > date.today().year:
            unknowns.append(f"Asks for a completed degree; you graduate in {gy}.")
        elif have >= need:
            passes.append("Degree level fits.")
        else:
            fails.append(f"Requires a {[k for k, v in LEVELS.items() if v == need][0]}'s degree or higher.")

    if job.get("mode") != "Remote" and job.get("country") and profile.get("country"):
        if profile["country"].lower() != job["country"].lower():
            wa = profile.get("work_auth")
            if job.get("sponsorship") is False and wa == "needs_sponsorship":
                fails.append("This role does not sponsor work authorization.")
            elif wa is None or job.get("sponsorship") is None:
                unknowns.append(f"Role is in {job['country']}; check work authorization.")
        else:
            passes.append("Location country matches.")

    if fails:
        status = "not_eligible"
    elif unknowns:
        status = "potentially_eligible" if passes else "requires_verification"
    else:
        status = "eligible"
    reasons = fails or unknowns or passes or ["No explicit restrictions found in the listing."]
    return {"status": status, "reasons": reasons, "unknowns": unknowns}
