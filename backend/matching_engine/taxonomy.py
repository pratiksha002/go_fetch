"""Skill vocabulary and text matching. One pass over the tokens, longest phrase first, so it stays fast on thousands of listings."""
import re

# canonical|alias, alias ...   (aliases are lowercase; the canonical name is always an alias too)
_TABLE = """
Python|python3
Java|core java,j2ee
JavaScript|js,ecmascript,es6,vanilla js
TypeScript|ts
C++|cpp
C#|csharp
Go|golang
Rust|
Kotlin|
Swift|swift
Scala|
Ruby|
PHP|
R|r programming,r language,rstudio
MATLAB|
Bash|shell scripting,shell script,bash scripting
Dart|
Perl|
Objective-C|objective c
Solidity|
VBA|excel vba
Julia|
SQL|
PL/SQL|plsql
HTML|html5
CSS|css3,scss,sass
React|react.js,reactjs,react js
Next.js|nextjs
Vue.js|vue,vuejs
Angular|angularjs
Svelte|
Node.js|nodejs,node js,node
Express.js|expressjs,express js
NestJS|nest.js
Redux|
jQuery|
Tailwind CSS|tailwind,tailwindcss
Bootstrap|
GraphQL|
REST APIs|rest api,restful,restful api,restful apis,rest apis,rest-api
gRPC|
WebSockets|websocket,web sockets
Django|
Flask|
FastAPI|
Spring Boot|springboot,spring framework,spring mvc
.NET|dotnet,.net core
ASP.NET|asp.net core
Laravel|
Ruby on Rails|rails,ror
Android|android development,android sdk
iOS|ios development
SwiftUI|
React Native|
Flutter|
Jetpack Compose|
Machine Learning|ml
Deep Learning|
Artificial Intelligence|ai
NLP|natural language processing
Computer Vision|
LLMs|llm,large language model,large language models
Generative AI|genai,gen ai
Reinforcement Learning|
scikit-learn|sklearn,scikit learn
TensorFlow|tensorflow
PyTorch|pytorch
Keras|
Hugging Face|huggingface,transformers
LangChain|
OpenCV|
XGBoost|
Pandas|
NumPy|
SciPy|
Matplotlib|
Seaborn|
Jupyter|jupyter notebook,jupyter notebooks
Statistics|statistical analysis,statistical modeling
A/B Testing|ab testing,a/b tests,experimentation
Time Series|time series analysis,forecasting
Feature Engineering|
MLOps|
Data Mining|
Data Analysis|data analytics,data analyst
Data Visualization|data visualisation,dashboarding,dashboards
Data Engineering|
Data Modeling|data modelling
Data Warehousing|data warehouse
ETL|elt,data pipelines,data pipeline
Business Intelligence|bi
Apache Spark|spark,pyspark,spark sql
Hadoop|hdfs,mapreduce
Kafka|apache kafka
Airflow|apache airflow
dbt|
Snowflake|
BigQuery|
Redshift|
Databricks|
Power BI|powerbi,power-bi
Tableau|
Looker|looker studio,data studio
Excel|microsoft excel,ms excel,advanced excel
Google Sheets|
SAS|
SPSS|
Alteryx|
PostgreSQL|postgres,psql
MySQL|mariadb
SQL Server|mssql,ms sql,t-sql,tsql
Oracle|oracle database
SQLite|
MongoDB|mongo
Redis|
Elasticsearch|elastic search,opensearch
Cassandra|
DynamoDB|
Firebase|
Neo4j|
NoSQL|
AWS|amazon web services,aws cloud
Azure|microsoft azure
GCP|google cloud,google cloud platform
Docker|containers,containerization
Kubernetes|k8s
Terraform|infrastructure as code,iac
Ansible|
Jenkins|
GitHub Actions|
GitLab CI|
CI/CD|continuous integration,continuous delivery
Git|github,gitlab,bitbucket,version control
Linux|unix
Nginx|
Prometheus|
Grafana|
Microservices|micro-services
Serverless|lambda
DevOps|
Networking|tcp/ip,computer networks
Cybersecurity|cyber security,information security,infosec
Penetration Testing|pentesting,pen testing
OWASP|
Cryptography|
Selenium|
Cypress|
Jest|
JUnit|
Pytest|
Postman|
Unit Testing|unit tests
Test Automation|automation testing,automated testing
Manual Testing|
Figma|
Adobe XD|xd
Photoshop|adobe photoshop
Illustrator|adobe illustrator
Canva|
UI Design|ui designing,visual design
UX Design|ux designing,interaction design
User Research|ux research,usability testing
Prototyping|prototypes
Wireframing|wireframes
Design Systems|design system
Product Management|product manager
Roadmapping|product roadmap
Agile|agile methodologies,agile methodology
Scrum|
Kanban|
Jira|
Project Management|
Financial Modeling|financial modelling,financial analysis
Accounting|bookkeeping
Tally|tally erp
SAP|
Salesforce|
CRM|
SEO|search engine optimization,search engine optimisation
Content Writing|copywriting,content creation,technical writing
Digital Marketing|performance marketing,social media marketing
Google Analytics|ga4
Sales|business development
Customer Support|customer service
Three.js|threejs
Embedded Systems|embedded c,firmware
IoT|internet of things
Robotics|ros
Blockchain|web3,smart contracts
Game Development|unity,unreal engine
Problem Solving|problem-solving,problem solver
Communication|communication skills,written communication,verbal communication
Teamwork|team player,collaboration,collaborative
Leadership|
Time Management|
Critical Thinking|analytical skills,analytical thinking
Adaptability|
Innovation|
Creativity|
"""

SOFT = {"Problem Solving", "Communication", "Teamwork", "Leadership", "Time Management", "Critical Thinking", "Adaptability",
        "Innovation", "Creativity"}
# an ambiguous word counts only when written with a capital letter (the way a skill list writes it)
CASE_SENSITIVE = {"swift", "node", "excel", "oracle", "sales"}

TAXONOMY: dict[str, list[str]] = {}
for _line in _TABLE.strip().splitlines():
    _canon, _, _al = _line.partition("|")
    TAXONOMY[_canon] = [a.strip() for a in _al.split(",") if a.strip()]
NO_SELF_ALIAS = {"Go", "R"}          # the bare letters are far too common in ordinary text; only their longer names count
_ALIAS: dict[str, str] = {}
for _canon, _als in TAXONOMY.items():
    for _a in _als + ([] if _canon in NO_SELF_ALIAS else [_canon.lower()]):
        _ALIAS.setdefault(_a, _canon)
_MAX_N = max(a.count(" ") + 1 for a in _ALIAS)

# skills that stand in for each other: knowing one earns partial credit for another in its group
GROUPS = [
    {"SQL", "PostgreSQL", "MySQL", "SQL Server", "Oracle", "SQLite", "PL/SQL"},
    {"TensorFlow", "PyTorch", "Keras"},
    {"AWS", "Azure", "GCP"},
    {"Power BI", "Tableau", "Looker"},
    {"React", "Vue.js", "Angular", "Svelte"},
    {"Django", "Flask", "FastAPI"},
    {"Node.js", "Express.js", "NestJS"},
    {"MongoDB", "DynamoDB", "Cassandra", "NoSQL"},
    {"Jenkins", "GitHub Actions", "GitLab CI", "CI/CD"},
    {"Machine Learning", "Deep Learning", "scikit-learn", "Artificial Intelligence"},
    {"Selenium", "Cypress", "Jest", "JUnit", "Pytest", "Test Automation", "Unit Testing"},
    {"Figma", "Adobe XD"},
    {"Hadoop", "Apache Spark", "Databricks"},
    {"Snowflake", "BigQuery", "Redshift", "Data Warehousing"},
    {"Scrum", "Agile", "Kanban"},
    {"Docker", "Kubernetes"},
]
RELATED: dict[str, set[str]] = {}
for _g in GROUPS:
    for _s in _g:
        RELATED.setdefault(_s, set()).update(_g - {_s})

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

_TOKEN = re.compile(r"(?i:\.net)\b|[A-Za-z0-9][A-Za-z0-9+#._\-/&]*")
_TRIM = ".,;:-_/&)("


def _tokens(text: str):
    """(original, lowercase) pairs; a token like python/java or ml/ai is split so each part can match."""
    out = []
    for m in _TOKEN.finditer(text or ""):
        raw = m.group(0)
        whole = raw.rstrip(_TRIM).lstrip("(")          # keep a leading dot: .NET
        if not whole:
            continue
        if "/" in whole and whole.lower() not in _ALIAS:
            out.extend((p, p.lower()) for p in whole.split("/") if p)
        else:
            out.append((whole, whole.lower()))
    return out


def extract_skills(text: str) -> list[str]:
    """Canonical skills in order of first appearance. Longest phrase wins ("github actions" before "github")."""
    toks = _tokens(text)
    found: list[str] = []
    i = 0
    while i < len(toks):
        hit = None
        for n in range(min(_MAX_N, len(toks) - i), 0, -1):
            key = " ".join(t[1] for t in toks[i:i + n])
            canon = _ALIAS.get(key)
            if canon and not (key in CASE_SENSITIVE and not toks[i][0][:1].isupper()):
                hit = (canon, n)
                break
        if hit:
            if hit[0] not in found:
                found.append(hit[0])
            i += hit[1]
        else:
            i += 1
    return found


def normalize_skill(name: str) -> str:
    n = (name or "").strip()
    return _ALIAS.get(n.lower(), n) if n.lower() not in CASE_SENSITIVE or n[:1].isupper() else n
