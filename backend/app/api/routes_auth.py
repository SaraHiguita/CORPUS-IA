from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (ACCESS_COOKIE, CSRF_COOKIE, MFA_COOKIE, REFRESH_COOKIE, clear_auth_cookies,
                          client_ip, set_auth_cookies)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import limiter
from app.core.security import decode_access_token, hash_token
from app.db.session import get_db
from app.models import RefreshToken, UserSession
from app.schemas.auth import LoginIn, LoginOut, MfaCodeIn, RegisterIn
from app.schemas.common import Message
from app.services import audit, auth
from app.services.audit import Actor

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _limit(request: Request, bucket: str, max_requests: int | None = None, window_seconds: int | None = None) -> None:
    s = get_settings()
    ip = client_ip(request) or "unknown"
    limit = max_requests if max_requests is not None else s.ip_login_limit
    window = window_seconds if window_seconds is not None else s.ip_login_window_seconds
    if not limiter.hit(f"{bucket}:{ip}", limit, window):
        audit.security_event("ip_rate_limited", "medium", ip=ip, details={"bucket": bucket})
        raise AppError(429, "rate_limited", "Demasiados intentos desde esta conexión. Espere unos minutos.")


@router.get("/csrf", response_model=Message)
def csrf(response: Response, request: Request) -> Message:
    """Issues the double-submit CSRF token (readable by JS, required as X-CSRF-Token header)."""
    token = request.cookies.get(CSRF_COOKIE) or secrets.token_urlsafe(32)
    response.set_cookie(CSRF_COOKIE, token, max_age=86400, path="/", httponly=False,
                        secure=get_settings().cookie_secure, samesite="strict")
    return Message()


@router.post("/login", response_model=LoginOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> LoginOut:
    _limit(request, "login")
    outcome = auth.login(db, body.email, body.password, client_ip(request), request.headers.get("user-agent"))
    s = get_settings()
    if outcome.kind == "mfa_required":
        response.set_cookie(MFA_COOKIE, outcome.challenge or "", max_age=s.mfa_challenge_minutes * 60,
                            path="/api/auth", httponly=True, secure=s.cookie_secure, samesite="strict")
        return LoginOut(status="mfa_required")
    if outcome.tokens is None:  # defensive: never issue cookies without a session
        raise AppError(500, "internal_error", "No se pudo iniciar la sesión.")
    set_auth_cookies(response, outcome.tokens.access, outcome.tokens.refresh)
    return LoginOut(status="ok")


@router.post("/register", response_model=LoginOut)
def register(body: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)) -> LoginOut:
    s = get_settings()
    _limit(request, "signup", s.signup_max_per_ip, s.signup_window_seconds)
    tokens = auth.register(db, org_name=body.org_name, org_slug=body.org_slug, full_name=body.full_name,
                           email=body.email, password=body.password, ip=client_ip(request),
                           user_agent=request.headers.get("user-agent"))
    set_auth_cookies(response, tokens.access, tokens.refresh)
    return LoginOut(status="ok")


@router.post("/mfa", response_model=LoginOut)
def mfa(body: MfaCodeIn, request: Request, response: Response, db: Session = Depends(get_db)) -> LoginOut:
    _limit(request, "mfa")
    tokens = auth.complete_mfa(db, request.cookies.get(MFA_COOKIE), body.code, client_ip(request),
                               request.headers.get("user-agent"))
    response.delete_cookie(MFA_COOKIE, path="/api/auth")
    set_auth_cookies(response, tokens.access, tokens.refresh)
    return LoginOut(status="ok")


@router.post("/refresh", response_model=Message)
def refresh(request: Request, response: Response, db: Session = Depends(get_db)) -> Message:
    try:
        tokens = auth.refresh(db, request.cookies.get(REFRESH_COOKIE), client_ip(request))
    except AppError:
        clear_auth_cookies(response)
        raise
    set_auth_cookies(response, tokens.access, tokens.refresh)
    return Message()


@router.post("/logout", response_model=Message)
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> Message:
    """Works even with an expired access token: falls back to the refresh cookie."""
    session: UserSession | None = None
    access = request.cookies.get(ACCESS_COOKIE)
    if access:
        try:
            session = db.get(UserSession, decode_access_token(access).session_id)
        except Exception:
            session = None
    if session is None and (rt := request.cookies.get(REFRESH_COOKIE)):
        row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(rt)))
        session = db.get(UserSession, row.session_id) if row else None
    if session is not None:
        auth.revoke_session(db, session, "logout")
        audit.record("auth.logout", "success",
                     Actor(user_id=session.user_id, org_id=session.organization_id, ip=client_ip(request)),
                     resource_type="session", resource_id=session.id)
    clear_auth_cookies(response)
    return Message()
