# Go Fetch

Finds internships and jobs automatically from company career boards (Greenhouse, Lever, Ashby), ranks them for each user, and emails a daily digest.

## Run
```bash
cd backend
pip install -r requirements.txt
ADMIN_EMAILS=you@example.com uvicorn app.main:app
# open http://localhost:8000
```
That is all. On startup the app registers the sources in `backend/sources_seed.json`, fetches them in the background, and repeats every `SYNC_INTERVAL_MINUTES` (default 180). New listings are embedded with Sentence Transformers (`all-MiniLM-L6-v2`, downloaded on first run). If the model cannot load, ranking falls back to TF-IDF.

Register, upload your resume on **Profile**, then browse **Discover**. The first fetch takes a few minutes; refresh to see listings.

## Sources
Providers (see `GET /api/admin/providers`): `greenhouse`, `lever`, `ashby`, `workable`, `recruitee`, `teamtailor`, `breezy`, and the experimental `workday`.
`ats_id` is the board slug from the company's careers URL (Workday: `tenant|shard|site`). Add sources in `backend/sources_seed.json` or via the admin API:
`POST /api/admin/sources`, `PATCH /api/admin/sources/{id}` (enable/disable, frequency), `POST /api/admin/sources/{id}/retry`, `GET /api/admin/runs` (per-run counts and errors).
A slug that doesn't exist is marked "failing" and retried with exponential backoff (up to 24h); one failing source never blocks the others, and a failed fetch never closes existing listings.

Scheduling uses a database lease per source, so the API's `AUTO_SYNC` thread and `python -m app.workers.discovery_worker` can't sync the same source twice. When you deploy a worker, set `AUTO_SYNC=false` on the API (docker-compose does).

## PostgreSQL + pgvector (recommended for production)
`docker compose -f infrastructure/docker-compose.yml up` then set `DATABASE_URL=postgresql+psycopg://gofetch:gofetch@localhost:5432/gofetch`. The app creates the `vector` extension, a `vector(384)` column and an HNSW cosine index itself. SQLite stores vectors as JSON and computes similarity in Python.

## Tests
`cd backend && python -m pytest -q`
