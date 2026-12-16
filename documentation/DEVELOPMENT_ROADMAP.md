# Development roadmap

| Milestone | Status | Notes |
|---|---|---|
| 1 Foundation | Done (local) | FastAPI, SQLAlchemy, JWT auth, consent, isolation tests. Postgres via compose; Next.js not used yet (static frontend). |
| 2 Profile intelligence | Done | PDF/DOCX parsing, taxonomy skills with origin, editable profile. LLM parsing and spaCy not added. |
| 3 Discovery | Partly done | Greenhouse/Lever/Ashby adapters, dedupe, closing, health. Auto-fetched in the background from a built-in source list. Tested with mocked responses shaped like the documented APIs; not yet run against the live endpoints. No Scrapy/Playwright career-page collectors yet. |
| 4 AI matching | Mostly done | Eligibility, Sentence Transformers embeddings, pgvector storage/retrieval, TF-IDF fallback, weighted ranking. Not yet verified with the real model or a real Postgres (no network in the build sandbox). No labelled evaluation set yet. |
| 5 Dashboard | Done (needs browser QA) | Wired to real APIs. |
| 6 Email | Partly done | Digest, idempotency, retry, Resend. Loop worker instead of Celery; per-user time zone scheduling not implemented. |
| 7 Production readiness | Not started | Alembic migrations, Sentry, load tests, Celery/Redis. |

## Multi-source upgrade
| Milestone | Status | Notes |
|---|---|---|
| 1 Audit | Done | Reported in chat; conflicts found and fixed (duplicate sync paths). |
| 2 Connector framework | Done | Async `BaseJobSource`, registry, HTTP retry/backoff/429, lease scheduler, `SyncRun`, provider provenance. |
| 3 ATS connectors | Built, unverified live | Workable, Recruitee, Breezy, Teamtailor (RSS field names not fully documented, parsed tolerantly), Workday (experimental). Tested on mocked payloads only. iCIMS skipped (no public API). |
| 4 Aggregators | Built, unverified live | TheirStack (request/response checked against its API reference), Adzuna, Jooble; query sources, credit caps and usage tracking, origin attribution, cross-source matching with confidence. Not yet run with real keys. |
| 5 LinkedIn | Decided | No official job-read API and no scraping; LinkedIn-originated jobs arrive via TheirStack with origin recorded. |
| 7 Source discovery | Built, unverified live | Board detection from stored URLs and robots-respecting page scans, validation, approval/rejection, per-cycle cap. Tested on mocked responses. |
| 6, 8-11 | Not started | Apollo, n8n, ingestion webhook, Celery/Redis decision, admin dashboard UI, deployment hardening. |

## Matching quality and email (latest)
| Item | Status | Notes |
|---|---|---|
| Skill vocabulary (~200) with required / nice-to-have split | Done | Token-based, fast; listings are re-read automatically on upgrade. |
| Experience, graduation years, degree level, seniority, employment type | Done | Heuristics on text; unknown stays unknown. Tested on written examples, not on a labelled dataset. |
| Related-skill credit, weighted skills, level warnings | Done | |
| Data-quality report and skill suggestions (Admin) | Done | Suggestions are heuristic. |
| Daily email of new listings | Done | SMTP and Resend; schedule, retries, no duplicates. Verified end to end against a local SMTP server; not yet against Gmail itself. |

## Fixed after a real run
- A job repeated inside one fetch (TheirStack paging) caused a UNIQUE-constraint crash, and the crash handler then broke the whole sync cycle. Links are now tracked per run, repeated ids are processed once, and a failed source is rolled back and recorded without affecting the others. Regression tests added.
