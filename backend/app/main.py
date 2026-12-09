import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import admin, auth, opportunities, profiles
from .database import Base, engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
Base.metadata.create_all(engine)   # use Alembic migrations in production (see DEPLOYMENT.md)

app = FastAPI(title="Go Fetch API", version="0.2.0")
for r in (auth.router, profiles.router, opportunities.router, admin.router):
    app.include_router(r)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    logging.getLogger("gofetch").exception("unhandled error on %s", request.url.path)
    return JSONResponse({"detail": "Something went wrong on our side. Try again in a moment."}, status_code=500)


@app.get("/api/health")
def health():
    return {"status": "ok"}


FRONT = Path(__file__).resolve().parents[2] / "frontend"
if FRONT.exists():
    app.mount("/assets", StaticFiles(directory=FRONT), name="assets")

    @app.get("/")
    def index():
        return FileResponse(FRONT / "index.html")
