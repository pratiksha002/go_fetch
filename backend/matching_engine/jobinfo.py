"""Reads structure out of a job description: required vs nice-to-have skills, experience, graduation years,
degree level, seniority and employment type. Pure text in, plain values out; unknown stays None, never guessed."""
import re

from .taxonomy import SOFT, extract_skills

ANALYSIS_VERSION = 2

_Q = "['’]?"
_HEAD_SHORT = 90
REQ_HEAD = re.compile(r"^(requirements?|qualifications?|minimum qualifications?|basic qualifications?|required (?:skills|qualifications)|skills required|"
                      r"what you" + _Q + r"ll need|what we" + _Q + r"re looking for|you have|you bring|must[- ]have|who you are|about you|your profile|"
                      r"responsibilities|what you" + _Q + r"ll do|the role|key responsibilities|your role|day[- ]to[- ]day)\b", re.I)
PREF_HEAD = re.compile(r"^(preferred(?: qualifications| skills| experience)?|nice[- ]to[- ]have|bonus(?: points)?|good[- ]to[- ]have|desirable|"
                       r"a plus|it" + _Q + r"s a plus|extra credit|additional qualifications?|great to have)\b", re.I)
NEUTRAL_HEAD = re.compile(r"^(about (?:us|the company|the team|" + r"[\w ]{2,30})|who we are|benefits|perks|what we offer|why join|our (?:mission|values|culture|story)|"
                          r"equal opportunity|how to apply|compensation|life at|diversity|salary)\b", re.I)
INLINE_PREF = re.compile(r"(?:is |are |as )?a plus\b|plus points?|\bbonus\b|nice[- ]to[- ]have|good[- ]to[- ]have|\bpreferred\b|\bdesirable\b|great to have", re.I)


def _lines(text: str) -> list[str]:
    if "\n" in text:
        return text.splitlines()
    return re.split(r"(?<=[.!?])\s+|\s{2,}", text)          # flat text: approximate lines with sentences


def split_skills(text: str) -> tuple[list[str], list[str]]:
    """(required, preferred). Skills under a 'preferred / nice to have' heading, or on a line that says so, are preferred.
    Skills under about-us / benefits headings are ignored. Everything else counts as required."""
    req: list[str] = []
    pref: list[str] = []
    section = None
    for raw in _lines(text or ""):
        s = raw.strip(" \t-*•–·")
        if not s:
            continue
        headingish = len(s) <= _HEAD_SHORT and (s.endswith(":") or len(s.split()) <= 6)
        if headingish and PREF_HEAD.match(s):
            section = "pref"
        elif headingish and NEUTRAL_HEAD.match(s):
            section = "neutral"
            continue
        elif headingish and REQ_HEAD.match(s):
            section = "req"
        if section == "neutral":
            continue
        target = pref if (section == "pref" or INLINE_PREF.search(s)) else req
        for k in extract_skills(s):
            if k not in target:
                target.append(k)
    return req, [k for k in pref if k not in req]


def _ctx(t: str, start: int, end: int, pad: int = 70) -> str:
    """The text around a match: its own line when the text has lines, otherwise a window of +-pad characters."""
    if "\n" in t:
        a, b = t.rfind("\n", 0, start) + 1, t.find("\n", end)
        return t[a:(len(t) if b < 0 else b)]
    return t[max(0, start - pad): end + pad]


def requirement_text(text: str) -> str:
    """The parts of a posting that state what the candidate must have: everything except nice-to-have and about-us/benefits."""
    keep, section = [], None
    for raw in _lines(text or ""):
        s = raw.strip(" \t-*•–·")
        if not s:
            continue
        headingish = len(s) <= _HEAD_SHORT and (s.endswith(":") or len(s.split()) <= 6)
        if headingish and PREF_HEAD.match(s):
            section = "pref"
        elif headingish and NEUTRAL_HEAD.match(s):
            section = "neutral"
            continue
        elif headingish and REQ_HEAD.match(s):
            section = "req"
        if section in ("pref", "neutral") or INLINE_PREF.search(s):
            continue
        keep.append(raw)
    return "\n".join(keep)


# ---------- experience ----------
_YEARS = re.compile(r"(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*(\d{1,2})\s*)?(?:years?|yrs?)\b", re.I)
_FRESHER = re.compile(r"\b(freshers?|fresh graduates?|entry[- ]level|new grads?|recent graduates?|no experience (?:required|needed)|0\s*(?:-|–|to)\s*1\s*years?)\b", re.I)


def parse_experience(text: str) -> float | None:
    """Minimum years of experience asked for. Only numbers that sit next to the word 'experience' count, so
    '10 years in business' is ignored. Several mentions: the smallest, to avoid wrongly rejecting people."""
    t = text or ""
    vals = []
    for m in _YEARS.finditer(t):
        window = _ctx(t, m.start(), m.end()).lower()
        about_company = re.search(r"\b(we|we've|our|company|firm)\b[^.\n]{0,25}$", t[max(0, m.start() - 40): m.start()], re.I)
        if ("experience" in window or " exp" in window) and not about_company:
            v = int(m.group(1))
            if v <= 30:
                vals.append(float(v))
    if vals:
        return min(vals)
    return 0.0 if _FRESHER.search(t) else None


# ---------- graduation years ----------
_Y = r"20\d\d"
_YLIST = rf"{_Y}(?:\s*(?:,|/|&|and|or|to|-|–)\s*{_Y})*"
_GRAD = [re.compile(rf"(?:class of|batch of|graduat\w+(?:\s+(?:in|by|between))?|passing out(?:\s+(?:in|of))?|pass-?outs?(?:\s+(?:in|of))?|batch)\s*[:\-]?\s*({_YLIST})", re.I),
         re.compile(rf"({_YLIST})\s*(?:batch|graduates?|pass-?outs?|grads?)\b", re.I)]


def parse_grad_years(text: str) -> list[int] | None:
    years: set[int] = set()
    for pat in _GRAD:
        for m in pat.finditer(text or ""):
            nums = [int(y) for y in re.findall(_Y, m.group(1))]
            if len(nums) == 2 and re.search(r"to|-|–", m.group(1)) and 0 < nums[1] - nums[0] <= 4:
                nums = list(range(nums[0], nums[1] + 1))
            years.update(y for y in nums if 2015 <= y <= 2035)
    return sorted(years) or None


# ---------- degree ----------
LEVELS = {"bachelor": 1, "master": 2, "phd": 3}
_DEG = [(3, re.compile(r"\b(ph\.?\s?d|doctorate|doctoral)\b", re.I)),
        (2, re.compile(r"\b(master" + _Q + r"?s?|m\.?\s?sc\.?|m\.?\s?tech|m\.?e\.?|mca|mba|msc|m\.?s\.?|m\.?com)(?=[\s,.;:/)]|$)", re.I)),
        (1, re.compile(r"\b(bachelor" + _Q + r"?s?|b\.?\s?sc\.?|b\.?\s?tech|b\.?e\.?|bca|bsc|b\.?s\.?|b\.?com|b\.?a\.?|undergraduate)(?=[\s,.;:/)]|$)", re.I))]
_DEG_CONTEXT = re.compile(r"degree|require|qualif|pursuing|enrolled|education|minimum|in computer|related field|engineering|science", re.I)
_OPTIONAL = re.compile(r"preferred|a plus|desirable|advantage|nice to have|bonus", re.I)
_EQUIV = re.compile(r"or equivalent|equivalent (?:practical )?experience|in lieu of|or relevant experience", re.I)
_PURSUING = re.compile(r"currently (?:pursuing|enrolled)|pursuing (?:a|an|your)|final[- ]year|students?\b", re.I)


def degree_level(text: str) -> int | None:
    """Highest degree level named in a profile's degree text (1 bachelor, 2 master, 3 PhD)."""
    best = None
    for lvl, pat in _DEG:
        if pat.search(text or ""):
            best = lvl if best is None else max(best, lvl)
    return best


def parse_degree_requirements(text: str) -> list[str] | None:
    """Degree levels a posting asks for as alternatives, e.g. ["bachelor", "master"]. None when it is optional,
    open to equivalent experience, aimed at students, or simply not stated."""
    t = text or ""
    if _EQUIV.search(t) or _PURSUING.search(t):
        return None
    levels = set()
    for lvl, pat in _DEG:
        for m in pat.finditer(t):
            w = _ctx(t, m.start(), m.end(), 60)
            if _DEG_CONTEXT.search(w) and not _OPTIONAL.search(w):
                levels.add(lvl)
    names = {v: k for k, v in LEVELS.items()}
    return [names[l] for l in sorted(levels)] or None


# ---------- seniority and type ----------
_SENIOR = re.compile(r"\b(senior|sr\.?|principal|staff|architect)\b", re.I)
_LEAD = re.compile(r"\b(lead|head of|director|vp|vice president|manager|chief)\b", re.I)
_ENTRY = re.compile(r"\b(junior|jr\.?|associate|entry[- ]level|graduate|trainee|apprentice|fresher|new grad)\b", re.I)
_INTERN = re.compile(r"\b(interns?|internships?)\b", re.I)


def detect_level(title: str, description: str, min_exp: float | None) -> str | None:
    t = title or ""
    if _INTERN.search(t):
        return "intern"
    if _LEAD.search(t):
        return "lead"
    if _SENIOR.search(t):
        return "senior"
    if _ENTRY.search(t):
        return "entry"
    if min_exp is not None:
        return "entry" if min_exp <= 1 else "mid" if min_exp < 5 else "senior"
    return None


def detect_employment(title: str, employment_type: str, description: str) -> str | None:
    e, t = (employment_type or "").lower(), (title or "").lower()
    if "intern" in t or "intern" in e:
        return "internship"
    if "part" in e or "part-time" in t or "part time" in t:
        return "part_time"
    if any(k in e for k in ("contract", "temporary", "freelance", "consult")) or "contract" in t:
        return "contract"
    if "full" in e or "permanent" in e:
        return "full_time"
    return None


def internship_hint(title: str, description: str) -> bool:
    """A title without the word 'intern' whose body is clearly about an internship."""
    if _LEAD.search(title or "") or _SENIOR.search(title or ""):
        return False
    d = description or ""
    return len(_INTERN.findall(d)) >= 2 or bool(re.search(r"\bstipend\b", d, re.I))


def enrich(title: str, description: str, employment_type: str = "") -> dict:
    """Everything the matching engine wants to know about a listing, from its text alone."""
    d = description or ""
    req, pref = split_skills(f"{title}\n{d}")
    must = requirement_text(d)                      # company claims and nice-to-haves must not become requirements
    exp = parse_experience(must)
    return {"skills": req, "preferred_skills": pref, "min_experience": exp, "grad_years": parse_grad_years(d),
            "degree_required": parse_degree_requirements(must), "level": detect_level(title, d, exp),
            "employment_type": detect_employment(title, employment_type, d), "internship_hint": internship_hint(title, d),
            "analysis_version": ANALYSIS_VERSION}
