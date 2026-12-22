"""Authentication context and authorization dependencies.

Every protected request: reads the access cookie -> validates the JWT (signature,
issuer, audience, expiry) -> re-checks in the database that the session is active,
the user is active, the organization is active and the membership is active ->
loads permissions. The organization always comes from this context, never from
client input.
"""

from __future__ import annotations

from dataclasses import dataclass

import jwt
from fastapi import Depends, Request, Response
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, forbidden, unauthorized
from app.core.security import decode_access_token, utcnow
from app.db.session import get_db
from app.models import Membership, Organization, User, UserSession
from app.repositories import identity as repo
from app.services import audit
from app.services.audit import Actor
from app.services.organizations import ActorCtx

ACCESS_COOKIE = "corpus_access"
REFRESH_COOKIE = "corpus_refresh"
MFA_COOKIE = "corpus_mfa"
CSRF_COOKIE = "corpus_csrf"

PASSWORD_CHANGE_ALLOWED = {"/api/me", "/api/me/password"}


def client_ip(request: Request) -> str | None:
    # No proxy headers are trusted: the app is served directly (or via the local Vite proxy).
    return request.client.host if request.client else None


def set_auth_cookies(response: Response, access: str, refresh: str) -> None:
    s = get_settings()
    response.set_cookie(ACCESS_COOKIE, access, max_age=s.access_token_minutes * 60, path="/api",
                        httponly=True, secure=s.cookie_secure, samesite="strict")
    response.set_cookie(REFRESH_COOKIE, refresh, max_age=s.session_max_days * 86400, path="/api/auth",
                        httponly=True, secure=s.cookie_secure, samesite="strict")


def clear_auth_cookies(response: Response) -> None:
    s = get_settings()
    for name, path in ((ACCESS_COOKIE, "/api"), (REFRESH_COOKIE, "/api/auth"), (MFA_COOKIE, "/api/auth")):
        response.delete_cookie(name, path=path, secure=s.cookie_secure, httponly=True, samesite="strict")


@dataclass
class AuthContext:
    user: User
    org: Organization
    membership: Membership
    session: UserSession
    permissions: frozenset[str]
    role_keys: frozenset[str]
    ip: str | None

    def actor(self) -> Actor:
        return Actor(user_id=self.user.id, org_id=self.org.id, ip=self.ip)

    def actor_ctx(self) -> ActorCtx:
        return ActorCtx(user_id=self.user.id, org_id=self.org.id, membership_id=self.membership.id,
                        permissions=self.permissions, role_keys=self.role_keys, ip=self.ip)


def get_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        raise unauthorized()
    try:
        claims = decode_access_token(token)
    except jwt.PyJWTError:
        raise unauthorized() from None

    now = utcnow()
    session = db.get(UserSession, claims.session_id)
    if (session is None or session.user_id != claims.user_id or session.organization_id != claims.org_id
            or not session.is_active(now)):
        raise unauthorized()
    user = db.get(User, claims.user_id)
    org = db.get(Organization, claims.org_id)
    membership = repo.get_membership_for_user(db, claims.org_id, claims.user_id)
    if (user is None or not user.is_active or org is None or org.status != "active"
            or membership is None or membership.status != "active"):
        raise unauthorized()

    # Read by the security middleware (resource-probing detection); never sent to the client.
    request.state.auth_user, request.state.auth_org = user.id, org.id
    if (now - session.last_seen_at).total_seconds() > 60:
        session.last_seen_at = now
        db.commit()

    ctx = AuthContext(
        user=user, org=org, membership=membership, session=session,
        permissions=frozenset(repo.permission_keys(membership)),
        role_keys=frozenset(r.key for r in membership.roles), ip=client_ip(request),
    )
    if user.must_change_password and request.url.path not in PASSWORD_CHANGE_ALLOWED:
        raise AppError(403, "password_change_required", "Debe cambiar su contraseña antes de continuar.")
    return ctx


def require(*permissions: str):
    needed = frozenset(permissions)

    def _dep(request: Request, ctx: AuthContext = Depends(get_auth)) -> AuthContext:
        if not needed <= ctx.permissions:
            audit.record("authz.check", "denied", ctx.actor(),
                         details={"path": request.url.path, "required": sorted(needed - ctx.permissions)})
            raise forbidden()
        return ctx

    return _dep
