import os
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import Document, User, UserPreference, UserProfile
from ..modules.profile_intelligence.extract import extract_text, parse_profile
from matching_engine.taxonomy import normalize_skill
from ..security import current_user

router = APIRouter(prefix="/api", tags=["profile"])
ALLOWED = {".pdf", ".docx"}


def _profile(db, user) -> UserProfile:
    p = db.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
    if not p:
        p = UserProfile(user_id=user.id, data={})
        db.add(p)
        db.flush()
    return p


def delete_user_files(db: Session, user: User):
    for d in db.scalars(select(Document).where(Document.user_id == user.id)):
        Path(d.path).unlink(missing_ok=True)


class ProfileIn(BaseModel):
    data: dict


def _clean(data: dict) -> dict:
    """Normalize and de-duplicate skills; keep the origin of each fact."""
    seen, skills = set(), []
    for s in data.get("skills", []):
        name = normalize_skill(s["name"] if isinstance(s, dict) else str(s))
        if name and name.lower() not in seen:
            seen.add(name.lower())
            skills.append({"name": name, "origin": s.get("origin", "stated") if isinstance(s, dict) else "stated"})
    return {**data, "skills": skills}


@router.get("/profile")
def get_profile(user: User = Depends(current_user), db: Session = Depends(get_db)):
    docs = db.scalars(select(Document).where(Document.user_id == user.id).order_by(Document.id.desc())).all()
    return {"profile": _profile(db, user).data,
            "documents": [{"id": d.id, "kind": d.kind, "filename": d.filename, "created_at": d.created_at.isoformat()} for d in docs]}


@router.put("/profile")
def put_profile(body: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = _profile(db, user)
    p.data = _clean(body.data)
    db.commit()
    return {"profile": p.data}


@router.post("/profile/documents", status_code=201)
async def upload(kind: str = Form("resume"), file: UploadFile = File(...),
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(422, "Upload a PDF or DOCX file.")
    content = await file.read()
    if len(content) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"Files must be under {settings.max_upload_mb} MB.")
    magic_ok = content[:4] == b"%PDF" if ext == ".pdf" else content[:2] == b"PK"
    if not magic_ok:
        raise HTTPException(422, "This file's contents do not match its extension.")
    folder = (Path(settings.upload_dir) / str(user.id)).resolve()
    path = folder / f"{uuid.uuid4().hex}{ext}"       # random name; never served as a static file
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    except OSError as exc:
        raise HTTPException(500, f"The server could not save the file to {folder}: {exc.strerror or exc}")
    doc = Document(user_id=user.id, kind=kind, filename=os.path.basename(file.filename), path=str(path))
    db.add(doc)
    db.commit()
    return {"id": doc.id, "filename": doc.filename}


@router.get("/profile/documents/{doc_id}")
def download(doc_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if not d or d.user_id != user.id:
        raise HTTPException(404, "Document not found.")
    return FileResponse(d.path, filename=d.filename)


@router.delete("/profile/documents/{doc_id}", status_code=204)
def delete_doc(doc_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if not d or d.user_id != user.id:
        raise HTTPException(404, "Document not found.")
    Path(d.path).unlink(missing_ok=True)
    db.delete(d)
    db.commit()


@router.post("/profile/analyze")
def analyze(doc_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(Document).where(Document.user_id == user.id)
    d = db.get(Document, doc_id) if doc_id else db.scalar(q.order_by(Document.id.desc()))
    if not d or d.user_id != user.id:
        raise HTTPException(404, "Upload a resume first.")
    try:
        parsed = parse_profile(extract_text(d.path))
    except Exception:
        raise HTTPException(422, "We could not read this file. Try exporting it as a text-based PDF or DOCX.")
    p = _profile(db, user)
    merged = dict(p.data)
    # explicit user edits win: only fill gaps and add newly found skills
    for k in ("degree", "grad_year"):
        if not merged.get(k) and parsed[k]:
            merged[k] = parsed[k]
    merged["links"] = {**parsed["links"], **(merged.get("links") or {})}
    merged["skills"] = (merged.get("skills") or []) + parsed["skills"]
    merged["projects"] = merged.get("projects") or parsed["projects"]
    p.data = _clean(merged)
    db.commit()
    return {"profile": p.data, "needs_review": True}


@router.get("/preferences")
def get_prefs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    return {"preferences": r.data if r else {}}


@router.put("/preferences")
def put_prefs(body: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = db.scalar(select(UserPreference).where(UserPreference.user_id == user.id))
    if not r:
        r = UserPreference(user_id=user.id, data={})
        db.add(r)
    r.data = {**(r.data or {}), **body.data}
    db.commit()
    return {"preferences": r.data}
