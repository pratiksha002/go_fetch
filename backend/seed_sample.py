"""Loads clearly flagged SAMPLE records for local development. Never used in production."""
from datetime import datetime, timedelta, timezone

from app.database import Base, SessionLocal, engine
from app.models import Opportunity

S = [
 ("Full Stack Developer Intern", "TechCorp India", "Internship", "Remote", None, 40000, ["React", "Node.js", "MongoDB", "TypeScript"], "Build scalable web applications with a modern tech stack, shipping features end to end.", "Unstop", 15, "6 months"),
 ("AI/ML Hackathon", "Google Developers", "Hackathon", "Hybrid", "Bangalore", 100000, ["Python", "Machine Learning", "TensorFlow", "PyTorch"], "48-hour hackathon focused on building AI solutions for social good.", "HackerEarth", 25, "48 hours"),
 ("Data Analyst Intern", "Amazon", "Internship", "On-site", "Hyderabad", 50000, ["SQL", "Python", "Excel", "Tableau"], "Analyze large datasets to derive business insights and prepare weekly reporting.", "Internshala", 20, "3 months"),
 ("UI/UX Design Intern", "Zomato", "Internship", "Remote", None, 35000, ["Figma", "Adobe XD", "User Research", "Prototyping"], "Design user experiences for millions of food lovers across India.", "Internshala", 30, "6 months"),
 ("Smart India Hackathon", "Government of India", "Hackathon", "On-site", "Multiple Cities", 100000, ["Problem Solving", "Innovation", "Teamwork"], "Solve real-world problems faced by government ministries.", "SIH Portal", 40, "36 hours"),
 ("Backend Developer Intern", "Razorpay", "Internship", "Hybrid", "Bangalore", 45000, ["Java", "Spring Boot", "SQL", "Microservices"], "Build payment infrastructure used by millions of businesses. Backend APIs and services.", "Razorpay Careers", 35, "6 months"),
 ("Junior ML Engineer", "Freshworks", "Job", "On-site", "Chennai", None, ["Python", "Machine Learning", "AWS", "SQL"], "Train and deploy ranking models for support products, including model deployment.", "Freshworks Careers", 50, "Full-time"),
 ("Cloud Platform Intern", "Infosys", "Internship", "Remote", None, None, ["AWS", "Node.js", "Java"], "Support the cloud team with deployment pipelines and monitoring dashboards.", "Infosys Careers", 25, "4 months"),
]
Base.metadata.create_all(engine)
with SessionLocal() as db:
    for i, (t, c, k, m, city, pay, sk, d, src, days, dur) in enumerate(S):
        key = f"sample:{i}"
        if not db.query(Opportunity).filter_by(canonical_key=key).first():
            db.add(Opportunity(canonical_key=key, title=t, company=c, type=k, mode=m, city=city, country="India",
                               pay_monthly=pay, description=d, skills=sk, duration=dur, source_name=f"{src} (sample)",
                               apply_url="https://example.com/sample", is_sample=True,
                               deadline=datetime.now(timezone.utc) + timedelta(days=days)))
    db.commit()
print("Sample records loaded.")
