# Go Fetch

AI-powered opportunity discovery: central source registry, ATS adapters, eligibility + semantic matching, dashboard, email digests.

## Run locally (SQLite, no Docker)
```bash
cd backend
pip install -r requirements.txt
python seed_sample.py            # optional: loads clearly flagged SAMPLE records
ADMIN_EMAILS=you@example.com uvicorn app.main:app --reload
# open http://localhost:8000
```
Register, upload a resume on **Profile**, then browse **Discover**.

## Add real sources (admin account only)
```bash
curl -X POST localhost:8000/api/admin/sources -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"company":"Example Co","ats":"greenhouse","ats_id":"<board-token>"}'
curl -X POST localhost:8000/api/admin/sources/1/sync -H "Authorization: Bearer $TOKEN"
```
`ats` is `greenhouse`, `lever` or `ashby`. `python -m app.workers.discovery_worker` syncs due sources and sends digests hourly.

## Tests
`cd backend && python -m pytest -q`

## Production notes
Set `SECRET_KEY`, `AUTO_VERIFY_EMAIL=false`, `SHOW_SAMPLE_DATA=false`, `RESEND_API_KEY`; use PostgreSQL (`infrastructure/docker-compose.yml`).

## Status
See `documentation/DEVELOPMENT_ROADMAP.md`.
