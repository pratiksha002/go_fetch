from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import JobSource
from ..security import admin_user
from ..services.sync import sync_due, sync_source
from ..sources import ADAPTERS

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(admin_user)])


class SourceIn(BaseModel):
    company: str
    ats: str
    ats_id: str
    website: str | None = None
    career_url: str | None = None
    frequency_hours: int = 24


@router.get("/sources")
def sources(db: Session = Depends(get_db)):
    return {"items": [{"id": s.id, "company": s.company, "ats": s.ats, "ats_id": s.ats_id, "health": s.health,
                       "last_success": s.last_success, "next_sync": s.next_sync, "last_error": s.last_error}
                      for s in db.scalars(select(JobSource))]}


@router.post("/sources", status_code=201)
def add_source(body: SourceIn, db: Session = Depends(get_db)):
    if body.ats not in ADAPTERS:
        raise HTTPException(422, f"ATS must be one of: {', '.join(ADAPTERS)}.")
    if db.scalar(select(JobSource).where(JobSource.ats == body.ats, JobSource.ats_id == body.ats_id)):
        raise HTTPException(409, "This source is already registered.")
    s = JobSource(**body.model_dump())
    db.add(s)
    db.commit()
    return {"id": s.id}


@router.post("/sources/{sid}/sync")
def sync_one(sid: int, db: Session = Depends(get_db)):
    s = db.get(JobSource, sid)
    if not s:
        raise HTTPException(404, "Source not found.")
    return sync_source(db, s)


@router.post("/sync-due")
def sync_all(db: Session = Depends(get_db)):
    return {"results": sync_due(db)}
