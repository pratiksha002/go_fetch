import re
from pathlib import Path

from matching_engine.taxonomy import extract_skills

HEAD = re.compile(r"^\s*(projects?|experience|work experience|education|skills|certifications?|achievements?|research|internships?)\s*:?\s*$", re.I)
DEGREES = [("B.Sc", r"b\.?\s?sc"), ("B.Tech", r"b\.?\s?tech"), ("B.E.", r"\bb\.?e\.?\b"), ("B.Com", r"b\.?com"),
           ("BCA", r"\bbca\b"), ("M.Sc", r"m\.?\s?sc"), ("M.Tech", r"m\.?\s?tech"), ("MCA", r"\bmca\b"), ("MBA", r"\bmba\b")]


def extract_text(path: str) -> str:
    ext = Path(path).suffix.lower()
    if ext == ".pdf":
        import pymupdf
        with pymupdf.open(path) as doc:
            return "\n".join(p.get_text() for p in doc)
    if ext == ".docx":
        import docx
        d = docx.Document(path)
        return "\n".join(p.text for p in d.paragraphs)
    raise ValueError("Only PDF and DOCX files are supported.")


def _sections(text: str) -> dict[str, list[str]]:
    cur, out = "top", {"top": []}
    for line in text.splitlines():
        if HEAD.match(line):
            cur = HEAD.match(line).group(1).lower().rstrip("s")
            out.setdefault(cur, [])
        elif line.strip():
            out[cur].append(line.strip())
    return out


def parse_profile(text: str) -> dict:
    """Deterministic extraction. Every skill is tagged with where it came from."""
    sec = _sections(text)
    skills = [{"name": s, "origin": "stated"} for s in extract_skills(text)]
    links = {}
    for key, pat in (("github", r"github\.com/[\w.-]+"), ("linkedin", r"linkedin\.com/in/[\w.-]+")):
        m = re.search(pat, text, re.I)
        if m:
            links[key] = "https://" + m.group(0)
    degree = next((n for n, p in DEGREES if re.search(p, text, re.I)), "")
    years = [int(y) for y in re.findall(r"(?:graduat\w*|expected|batch|class of)\D{0,25}(20\d\d)", text, re.I)]
    projects, buf = [], None
    for line in sec.get("project", []):
        if not line.startswith(("-", "•", "*")):
            buf = {"title": line[:120], "description": "", "tech": []}
            projects.append(buf)
        elif buf is not None:
            buf["description"] += " " + line.lstrip("-•* ")
    for p in projects:
        p["tech"] = extract_skills(p["title"] + " " + p["description"])
    return {"degree": degree, "grad_year": max(years) if years else None, "links": links,
            "skills": skills, "projects": projects[:8], "text_length": len(text)}
