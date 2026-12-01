"""Server-side expiring sessions with Argon2id and CSRF protection."""

import hashlib
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .common import audit, aware
from .config import COOKIE_NAME, COOKIE_SECURE, SESSION_HOURS
from .db import get_db
from .models import AdminUser, AuthSession, LoginAttempt, utcnow
from .schemas import AccountChange, Credentials

router = APIRouter(prefix="/api/auth", tags=["authentication"])
password_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)


def password_valid(password, encoded):
    try:
        return password_hasher.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


def optional_admin(request: Request, db: Session = Depends(get_db)):
    raw = request.cookies.get(COOKIE_NAME)
    if not raw:
        return None
    session = db.get(AuthSession, hashlib.sha256(raw.encode()).hexdigest())
    if not session or aware(session.expires_at) <= utcnow():
        return None
    user = db.get(AdminUser, session.user_id)
    if user:
        request.state.auth_session = session
    return user


def require_admin(request: Request, user=Depends(optional_admin)):
    if user is None:
        raise HTTPException(401, "请先登录")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        supplied = request.headers.get("X-CSRF-Token", "")
        if not secrets.compare_digest(supplied, request.state.auth_session.csrf_token):
            raise HTTPException(403, "安全令牌已失效，请刷新页面")
    return user


def establish_session(db, user, response):
    token = secrets.token_urlsafe(48)
    csrf = secrets.token_urlsafe(32)
    db.add(
        AuthSession(
            id=hashlib.sha256(token.encode()).hexdigest(),
            user_id=user.id,
            csrf_token=csrf,
            expires_at=utcnow() + timedelta(hours=SESSION_HOURS),
        )
    )
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=SESSION_HOURS * 3600,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        path="/",
    )
    return session_view(user.username, csrf)


def session_view(username, csrf):
    return {
        "username": username,
        "csrf_token": csrf,
        "draft_scope": hashlib.sha256(csrf.encode()).hexdigest()[:32],
    }


@router.get("/status")
def status(user=Depends(optional_admin), db: Session = Depends(get_db)):
    return {"initialized": db.get(AdminUser, 1) is not None, "authenticated": user is not None}


@router.post("/setup", status_code=201)
def setup(payload: Credentials, response: Response, db: Session = Depends(get_db)):
    if db.get(AdminUser, 1):
        raise HTTPException(409, "管理员已初始化")
    if len(payload.password) < 10:
        raise HTTPException(422, "密码至少10位")
    user = AdminUser(id=1, username=payload.username, password_hash=password_hasher.hash(payload.password))
    db.add(user)
    db.flush()
    result = establish_session(db, user, response)
    audit(db, "auth.setup", "admin", 1)
    db.commit()
    return result


@router.post("/login")
def login(payload: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
    peer = request.client.host if request.client else "local"
    key = hashlib.sha256(peer.encode()).hexdigest()
    cutoff = utcnow() - timedelta(minutes=15)
    db.execute(delete(LoginAttempt).where(LoginAttempt.created_at < cutoff))
    attempts = db.scalar(select(func.count()).select_from(LoginAttempt).where(LoginAttempt.key == key))
    if attempts >= 10:
        db.commit()
        raise HTTPException(429, "登录失败次数过多，请15分钟后再试", headers={"Retry-After": "900"})
    user = db.get(AdminUser, 1)
    if (
        not user
        or not secrets.compare_digest(user.username.encode(), payload.username.encode())
        or not password_valid(payload.password, user.password_hash)
    ):
        db.add(LoginAttempt(key=key))
        db.commit()
        raise HTTPException(401, "用户名或密码错误")
    db.execute(delete(LoginAttempt).where(LoginAttempt.key == key))
    db.execute(delete(AuthSession).where(AuthSession.expires_at < utcnow()))
    result = establish_session(db, user, response)
    audit(db, "auth.login", "admin", user.id)
    db.commit()
    return result


@router.get("/me")
def me(request: Request, user=Depends(require_admin)):
    return session_view(user.username, request.state.auth_session.csrf_token)


@router.post("/logout")
def logout(request: Request, response: Response, user=Depends(require_admin), db: Session = Depends(get_db)):
    db.delete(request.state.auth_session)
    audit(db, "auth.logout", "admin", user.id)
    db.commit()
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.patch("/account")
def change_account(
    payload: AccountChange,
    request: Request,
    response: Response,
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not password_valid(payload.current_password, user.password_hash):
        raise HTTPException(403, "当前密码不正确")
    if payload.username is not None:
        user.username = payload.username
    if payload.new_password is not None:
        user.password_hash = password_hasher.hash(payload.new_password)
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    result = establish_session(db, user, response)
    audit(db, "auth.account-change", "admin", user.id)
    db.commit()
    return result
