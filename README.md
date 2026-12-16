# Go Fetch

Finds internships and jobs automatically from company career boards (Greenhouse, Lever, Ashby), ranks them for each user, and emails a daily digest.

## Run
```bash
cd backend
pip install -r requirements.txt
ADMIN_EMAILS=you@example.com uvicorn app.main:app
# open http://localhost:8000
```
Create `backend/.env` first (see `.env.example`); at minimum set `SECRET_KEY` to 32+ random characters (changing it signs everyone out) and `ADMIN_EMAILS`. Optionally set `HF_TOKEN` to speed up the one-time model download.

On startup the app registers the sources in `backend/sources_seed.json`, fetches them in the background, and repeats every `SYNC_INTERVAL_MINUTES` (default 180). New listings are embedded with Sentence Transformers (`all-MiniLM-L6-v2`, downloaded on first run). If the model cannot load, ranking falls back to TF-IDF.

Register, upload your resume on **Profile**, then browse **Discover**. The first fetch takes a few minutes; refresh to see listings.

## Receiving emails (daily list of new listings)
The app emails you one digest a day: the **new** listings since your last email that match your profile, best first (home country first), up to the number you choose. Nothing is sent if there is nothing new.
With no email service configured it only writes digests to the server log, so set one up:

**Gmail (simplest for personal use)**
1. Turn on 2-Step Verification for your Google account, then create an **App Password** (Google Account, Security, 2-Step Verification, App passwords; the menu names change). Copy the 16 characters. Your normal password will not work.
2. Add to `backend\.env`, then restart:
```
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=you@gmail.com
SMTP_PASSWORD=the-16-character-app-password
```
3. In the app open **Settings, Email**. It should say "Digests are sent to ...". Press **Send a test email**; check your spam folder if it doesn't arrive.
4. Choose the hour (in your own time zone), how many listings per email, and the minimum match.

Any other SMTP provider works the same way (port 587 for STARTTLS, 465 for SSL). Resend also works (`RESEND_API_KEY`, and `EMAIL_FROM` on a domain verified in Resend).
Good to know: the digest is sent by the running app, once per day, at or after your chosen hour; if the app was off at that hour it sends when it next starts that day. Failed sends are retried up to 3 times 30 minutes apart. **Send a sample digest now** emails the best listings from the last week without using up tomorrow's. `/api/health` shows `email_delivery`.

## Matching quality
Listings are read for ~200 skills, split into required and nice-to-have (using headings like "Requirements" and "Nice to have"), plus experience, graduation years, degree level, seniority and employment type. Related skills earn partial credit (PostgreSQL when you know SQL), nice-to-haves count less than requirements, and degree rules compare levels (a B.Sc is not rejected for "Bachelor's degree"). Stored listings are re-read automatically after an upgrade; Admin, Listing data quality shows coverage and lists terms that look like skills the app does not know yet.

## Home-country priority and themes
Listings in your home country (default **India**; change or clear it in Settings → Home country, or set `PRIORITY_COUNTRY` in `.env`) are listed first under "Best match". Nothing is hidden, and the match percentage on each card is not inflated; it only changes the order (`PRIORITY_BONUS`, default 12 points). The digest and recommendations use the same order, and the other sort options ignore it.
Light and dark themes: the **Dark/Light** button sits in the top bar (and on the login page). The first visit follows your system setting, and your choice is remembered.

## Admin screen
Log in with an email listed in `ADMIN_EMAILS` and an **Admin** link appears in the top bar. It shows each source's health, last sync, jobs fetched, and the error if it's failing, with buttons to sync, retry, enable/disable and approve/reject discovered sources. It also shows paid-provider usage this month and where listings come from (including the original site, such as linkedin.com, when a provider reports it).

## Check that it's configured
Open http://localhost:8000/api/health (no login needed). It lists which `.env` file was found, which providers have keys, whether `ADMIN_EMAILS` is set, and whether the embedding model loaded. Common Windows problem: the settings file saved as `.env.txt`; turn on "File name extensions" in File Explorer and rename it to exactly `.env`. The file can live in `backend\` (next to `requirements.txt`) or the repo root. Set `HEALTH_DETAILS=false` in production.
If the model fails with "Application Control policy has blocked this file", Windows is blocking a library file; try `pip install --force-reinstall --no-cache-dir regex`, or set `EMBEDDINGS_ENABLED=false` (ranking then uses the keyword method).

## Sources
Providers (see `GET /api/admin/providers`): `greenhouse`, `lever`, `ashby`, `workable`, `recruitee`, `teamtailor`, `breezy`, and the experimental `workday`.
`ats_id` is the board slug from the company's careers URL (Workday: `tenant|shard|site`). Add sources in `backend/sources_seed.json` or via the admin API:
`POST /api/admin/sources`, `PATCH /api/admin/sources/{id}` (enable/disable, frequency), `POST /api/admin/sources/{id}/retry`, `GET /api/admin/runs` (per-run counts and errors).
A slug that doesn't exist is marked "failing" and retried with exponential backoff (up to 24h); one failing source never blocks the others, and a failed fetch never closes existing listings.

Scheduling uses a database lease per source, so the API's `AUTO_SYNC` thread and `python -m app.workers.discovery_worker` can't sync the same source twice. When you deploy a worker, set `AUTO_SYNC=false` on the API (docker-compose does).

## Source discovery
After each sync cycle the app looks at the apply links it already holds. A link into a supported board (Greenhouse, Lever, Ashby, Workable, Recruitee, Teamtailor, Breezy) names that company's board; unknown boards are validated with a real fetch and, if they pass, registered and synced automatically (`AUTO_APPROVE_DISCOVERED=false` holds them as *pending* for an admin instead). Dead boards are remembered as *rejected* and not re-checked; temporary failures are retried next cycle. At most `DISCOVERY_MAX_NEW_PER_CYCLE` boards are added per cycle.
Admin endpoints: `POST /api/admin/discovery/run`, `POST /api/admin/discovery/scan` (careers-page URLs; robots.txt is respected and nothing is fetched if it disallows), `GET /api/admin/sources?approval=pending`, `POST /api/admin/sources/{id}/approve|reject`.
Unknown or unsupported sites are never crawled or registered automatically.

## Aggregators (optional, off until configured)
Query-based providers add jobs beyond the registered company boards. Add the credentials to `backend/.env`; matching sources from `backend/queries_seed.json` (India internships and junior data/ML roles) are then registered automatically.

| Provider | Settings | Notes |
|---|---|---|
| TheirStack | `THEIRSTACK_API_KEY` | Includes LinkedIn-originated postings, with the origin recorded on each listing. 1 credit per job returned; `THEIRSTACK_MONTHLY_CREDIT_CAP` (default 200, the free tier) is a hard stop. Each run fetches only jobs discovered since the last run. |
| Adzuna | `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `ADZUNA_TERMS_ACCEPTED=true` | Adzuna's terms require a licence for commercial use; confirm yours before enabling. Descriptions are snippets. |
| Jooble | `JOOBLE_API_KEY` | Snippets only; commercial terms not verified. |

Aggregator listings never overwrite a company board's own text, never close board jobs, and age out after 45 days if no board vouches for them. `GET /api/admin/usage` shows this month's requests, credits, cap and estimated cost.

## PostgreSQL + pgvector (recommended for production)
`docker compose -f infrastructure/docker-compose.yml up` then set `DATABASE_URL=postgresql+psycopg://gofetch:gofetch@localhost:5432/gofetch`. The app creates the `vector` extension, a `vector(384)` column and an HNSW cosine index itself. SQLite stores vectors as JSON and computes similarity in Python.

## Tests
`cd backend && python -m pytest -q`
