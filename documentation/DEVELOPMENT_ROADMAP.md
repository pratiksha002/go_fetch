# Development roadmap

| Milestone | Status | Notes |
|---|---|---|
| 1 Foundation | Done (local) | FastAPI, SQLAlchemy, JWT auth, consent, isolation tests. Postgres via compose; Next.js not used yet (static frontend). |
| 2 Profile intelligence | Done | PDF/DOCX parsing, taxonomy skills with origin, editable profile. LLM parsing and spaCy not added. |
| 3 Discovery | Partly done | Greenhouse/Lever/Ashby adapters, dedupe, closing, health. Tested with mocked API shapes only; live endpoints unverified. No Scrapy/Playwright career-page collectors yet. |
| 4 AI matching | Partly done | Eligibility, TF-IDF + concept inference, weighted ranking. Sentence Transformers/pgvector and labelled evaluation set not added. |
| 5 Dashboard | Done (needs browser QA) | Wired to real APIs. |
| 6 Email | Partly done | Digest, idempotency, retry, Resend. Loop worker instead of Celery; per-user time zone scheduling not implemented. |
| 7 Production readiness | Not started | Alembic migrations, Sentry, load tests, Celery/Redis. |
