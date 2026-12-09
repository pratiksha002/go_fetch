import re

# canonical name -> aliases (lowercase)
TAXONOMY: dict[str, list[str]] = {
    "Python": ["python"], "Java": ["java"], "JavaScript": ["javascript", "js", "ecmascript"],
    "TypeScript": ["typescript"], "React": ["react", "react.js", "reactjs"], "Node.js": ["node.js", "nodejs", "node"],
    "Next.js": ["next.js", "nextjs"], "SQL": ["sql", "mysql", "postgresql", "postgres", "sqlite"],
    "MongoDB": ["mongodb", "mongo"], "Machine Learning": ["machine learning", "ml"],
    "Deep Learning": ["deep learning"], "TensorFlow": ["tensorflow"], "PyTorch": ["pytorch"],
    "scikit-learn": ["scikit-learn", "sklearn"], "Pandas": ["pandas"], "NumPy": ["numpy"],
    "FastAPI": ["fastapi"], "Flask": ["flask"], "Django": ["django"], "Spring Boot": ["spring boot", "springboot"],
    "AWS": ["aws", "amazon web services"], "Docker": ["docker"], "Kubernetes": ["kubernetes", "k8s"],
    "Git": ["git", "github"], "Excel": ["excel"], "Tableau": ["tableau"], "Power BI": ["power bi", "powerbi"],
    "Figma": ["figma"], "Adobe XD": ["adobe xd"], "User Research": ["user research"], "Prototyping": ["prototyping"],
    "Microservices": ["microservices"], "Redis": ["redis"], "C++": ["c++"], "Go": ["golang"],
    "NLP": ["nlp", "natural language processing"], "Data Analysis": ["data analysis", "data analytics"],
    "REST APIs": ["rest api", "rest apis", "restful"], "Three.js": ["three.js", "threejs"],
    "Problem Solving": ["problem solving", "problem-solving"], "Teamwork": ["teamwork"], "Innovation": ["innovation"],
}
_ALIAS = {a: canon for canon, al in TAXONOMY.items() for a in al}
_ALIAS.update({c.lower(): c for c in TAXONOMY})
_PATTERNS = [(canon, re.compile(r"(?<![\w+#.])" + re.escape(a) + r"(?![\w+#]|\.\w)", re.I))
             for a, canon in _ALIAS.items() if a != "go"]

# concept inference: (concept, skills that jointly imply it, trigger phrases in job text)
CONCEPTS = [
    ("ML model deployment", {"FastAPI", "Flask", "Docker", "Machine Learning", "scikit-learn", "AWS"},
     ["model deployment", "deploy models", "mlops", "model serving", "productionize", "deploying ml"]),
    ("Backend development", {"FastAPI", "Flask", "Django", "Node.js", "Spring Boot", "REST APIs", "SQL"},
     ["backend", "back-end", "server-side", "apis"]),
    ("Data analysis", {"Python", "Pandas", "SQL", "Excel", "Tableau", "Power BI", "NumPy"},
     ["data analysis", "analytics", "insights", "reporting", "dashboards"]),
    ("Frontend development", {"React", "JavaScript", "TypeScript", "Next.js"},
     ["frontend", "front-end", "ui development", "web applications"]),
]


def normalize_skill(name: str) -> str:
    n = name.strip()
    return _ALIAS.get(n.lower(), n)


def extract_skills(text: str) -> list[str]:
    found = []
    for canon, pat in _PATTERNS:
        if canon not in found and pat.search(text or ""):
            found.append(canon)
    return found
