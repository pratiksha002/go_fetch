import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import admin, auth, opportunities, profiles
from .database import prepare_schema

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
prepare_schema()

from contextlib import asynccontextmanager

from .config import settings


@asynccontextmanager
async def lifespan(_):
    if settings.auto_sync:
        from .services import autosync
        autosync.start()
    yield


app = FastAPI(title="Go Fetch API", version="0.3.0", lifespan=lifespan)
for r in (auth.router, profiles.router, opportunities.router, admin.router):
    app.include_router(r)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    logging.getLogger("gofetch").exception("unhandled error on %s", request.url.path)
    detail = f"Something went wrong on our side ({type(exc).__name__}). Try again in a moment."
    if settings.secret_key.startswith("dev"):          # local development only; never exposed with a real SECRET_KEY
        detail = f"{type(exc).__name__}: {str(exc)[:200]}"
    return JSONResponse({"detail": detail}, status_code=500)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    from fastapi import Response
    return Response(status_code=204)


@app.get("/api/health")
def health():
    return {"status": "ok"}


FRONT = Path(__file__).resolve().parents[2] / "frontend"
if FRONT.exists():
    app.mount("/assets", StaticFiles(directory=FRONT), name="assets")

    @app.get("/")
    def index():
        return FileResponse(FRONT / "index.html")
