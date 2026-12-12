import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import User, UserPreference, UserProfile
from ..security import client_key, create_token, current_user, hash_password, is_admin_email, rate_limit, verify_password

router = APIRouter(prefix="/api", tags=["auth"])


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=160)
    consent: bool


class LoginIn(BaseModel):
    email: EmailStr
    password: str


@router.post("/auth/register", status_code=201)
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(client_key(request, "register"), 10)
    if not body.consent:
        raise HTTPException(422, "You need to accept the data consent to create an account.")
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "An account with this email already exists.")
    user = User(email=body.email.lower(), password_hash=hash_password(body.password), full_name=body.full_name,
                verified=settings.auto_verify_email, verify_token=secrets.token_urlsafe(24),
                consent_at=datetime.now(timezone.utc))
    db.add(user)
    db.flush()
    db.add(UserProfile(user_id=user.id, data={}))
    db.add(UserPreference(user_id=user.id, data={}))
    db.commit()
    out = {"message": "Account created."}
    if not settings.auto_verify_email:
        out["message"] = "Check your email to verify your account."
        out["dev_verify_token"] = user.verify_token if settings.secret_key.startswith("dev") else None
    return out


@router.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(client_key(request, "login"), 10)
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Email or password is incorrect.")
    if not user.verified:
        raise HTTPException(403, "Verify your email before signing in.")
    return {"token": create_token(user.id), "user": {"id": user.id, "email": user.email, "full_name": user.full_name, "is_admin": is_admin_email(user.email)}}


@router.post("/auth/verify-email")
def verify_email(token: str, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.verify_token == token))
    if not user:
        raise HTTPException(400, "This verification link is not valid.")
    user.verified, user.verify_token = True, None
    db.commit()
    return {"message": "Email verified. You can sign in."}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "email": user.email, "full_name": user.full_name, "is_admin": is_admin_email(user.email)}


@router.delete("/me", status_code=204)
def delete_account(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from .profiles import delete_user_files
    delete_user_files(db, user)
    db.delete(user)
    db.commit()
