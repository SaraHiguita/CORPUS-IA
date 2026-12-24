"""Login, MFA challenge, sessions and rotating refresh tokens."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

import jwt
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, unauthorized
from app.core.security import (burn_password_check, create_access_token, create_mfa_challenge,
                               decode_mfa_challenge, hash_password, hash_token, new_opaque_token,
                               password_needs_rehash, password_policy_errors, utcnow, verify_password)
from app.models import Membership, Organization, RefreshToken, User, UserSession
from app.repositories import identity as repo
from app.services import audit, mfa
from app.services.audit import Actor

def invalid_login() -> AppError:
    return AppError(
        401, "invalid_credentials",
        "Correo o contraseña incorrectos, o la cuenta está bloqueada temporalmente.",
    )


@dataclass
class Tokens:
    access: str
    refresh: str
    session: UserSession


@dataclass
class LoginOutcome:
    kind: str                      # "session" | "mfa_required"
    tokens: Tokens | None = None
    challenge: str | None = None


def _register_failure(db: Session, user: User, ip: str | None, reason: str) -> None:
    s = get_settings()
    now = utcnow()
    user.failed_login_count += 1
    locked = False
    if user.failed_login_count >= s.login_max_failures:
        extra = user.failed_login_count - s.login_max_failures
        seconds = min(s.lockout_base_seconds * (2 ** min(extra, 16)), s.lockout_max_seconds)
        user.locked_until = now + timedelta(seconds=seconds)
        locked = True
    db.commit()
    # Attribute the event to the user's organization so its security officers can see it.
    membership = repo.first_active_membership(db, user.id)
    org_id = membership.organization_id if membership else None
    audit.record("auth.login", "failure", Actor(user_id=user.id, org_id=org_id, ip=ip), resource_type="user",
                 resource_id=user.id, details={"reason": reason, "failed_count": user.failed_login_count})
    if locked:
        audit.security_event("account_locked", "medium", org_id=org_id, user_id=user.id, ip=ip,
                             details={"failed_count": user.failed_login_count})


def login(db: Session, email: str, password: str, ip: str | None, user_agent: str | None) -> LoginOutcome:
    now = utcnow()
    user = repo.get_user_by_email(db, email)
    if user is None:
        burn_password_check(password)
        audit.record("auth.login", "failure", Actor(ip=ip), details={"reason": "invalid_credentials"})
        raise invalid_login()
    if user.locked_until and user.locked_until > now:
        burn_password_check(password)
        audit.record("auth.login", "denied", Actor(user_id=user.id, ip=ip), resource_type="user",
                     resource_id=user.id, details={"reason": "locked"})
        raise invalid_login()
    if not verify_password(user.password_hash, password):
        _register_failure(db, user, ip, "invalid_credentials")
        raise invalid_login()
    membership = repo.first_active_membership(db, user.id)
    if not user.is_active or membership is None:
        audit.record("auth.login", "denied", Actor(user_id=user.id, ip=ip), resource_type="user",
                     resource_id=user.id, details={"reason": "inactive"})
        raise invalid_login()

    user.failed_login_count = 0
    user.locked_until = None
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    db.commit()

    if user.mfa_enabled:
        audit.record("auth.login", "success", Actor(user_id=user.id, org_id=membership.organization_id, ip=ip),
                     details={"stage": "password", "mfa_required": True})
        return LoginOutcome("mfa_required", challenge=create_mfa_challenge(user.id, membership.organization_id))

    tokens = create_session(db, user, membership.organization_id, ip, user_agent, mfa_verified=False)
    audit.record("auth.login", "success", Actor(user_id=user.id, org_id=membership.organization_id, ip=ip),
                 resource_type="session", resource_id=tokens.session.id)
    return LoginOutcome("session", tokens=tokens)


def register(db: Session, *, org_name: str, org_slug: str, full_name: str, email: str, password: str,
             ip: str | None, user_agent: str | None) -> Tokens:
    """Self-service signup: creates a new isolated organization with the registrant as its owner.

    Never grants membership in an existing organization; password policy, slug rules,
    rate limiting and audit logging are the same as for CLI bootstrap.
    """
    s = get_settings()
    if not s.allow_public_signup:
        raise AppError(403, "signup_disabled", "El registro público está desactivado en este servidor.")
    email = email.strip().lower()
    full_name = full_name.strip()
    org_name = org_name.strip()
    org_slug = org_slug.strip()
    errors = password_policy_errors(password, email, full_name)
    if errors:
        raise AppError(400, "weak_password", "Contraseña débil: " + " ".join(errors))
    if repo.get_user_by_email(db, email):
        raise AppError(409, "email_exists", "Ya existe una cuenta con ese correo electrónico.")

    # Imported here to avoid a circular import: organizations imports auth.
    from app.services import organizations

    org = organizations.create_organization(db, org_name, org_slug)
    user = User(email=email, full_name=full_name, password_hash=hash_password(password),
                must_change_password=False, password_changed_at=utcnow())
    db.add(user)
    db.flush()
    owner = repo.get_roles_by_keys(db, org.id, ["owner"])
    db.add(Membership(organization_id=org.id, user_id=user.id, roles=owner))
    try:
        db.flush()
        tokens = create_session(db, user, org.id, ip, user_agent, mfa_verified=False)
    except IntegrityError:
        db.rollback()
        raise AppError(409, "email_exists", "Ya existe una cuenta con ese correo electrónico.") from None
    actor = Actor(user_id=user.id, org_id=org.id, ip=ip)
    audit.record("org.bootstrap", "success", actor, resource_type="organization", resource_id=org.id,
                 details={"source": "signup", "owner_user_id": user.id})
    audit.record("auth.register", "success", actor, resource_type="session", resource_id=tokens.session.id)
    return tokens


def complete_mfa(db: Session, challenge: str | None, code: str, ip: str | None,
                 user_agent: str | None) -> Tokens:
    expired = unauthorized("El paso de verificación venció. Inicie sesión de nuevo.")
    if not challenge:
        raise expired
    try:
        user_id, org_id, _ = decode_mfa_challenge(challenge)
    except jwt.PyJWTError:
        raise expired from None
    user = repo.get_user(db, user_id)
    now = utcnow()
    if user is None or not user.is_active or not user.mfa_enabled:
        raise expired
    if user.locked_until and user.locked_until > now:
        raise invalid_login()
    membership = repo.get_membership_for_user(db, org_id, user.id)
    org = repo.get_org(db, org_id)
    if membership is None or membership.status != "active" or org is None or org.status != "active":
        raise expired
    if not mfa.verify(db, user, code):
        db.rollback()
        _register_failure(db, user, ip, "invalid_mfa_code")
        raise AppError(401, "invalid_mfa_code", "El código no es correcto.")
    user.failed_login_count = 0
    db.commit()
    tokens = create_session(db, user, org_id, ip, user_agent, mfa_verified=True)
    audit.record("auth.mfa", "success", Actor(user_id=user.id, org_id=org_id, ip=ip),
                 resource_type="session", resource_id=tokens.session.id)
    return tokens


def create_session(db: Session, user: User, org_id: str, ip: str | None, user_agent: str | None,
                   mfa_verified: bool) -> Tokens:
    s = get_settings()
    now = utcnow()
    session = UserSession(
        user_id=user.id, organization_id=org_id, created_at=now, last_seen_at=now,
        expires_at=now + timedelta(days=s.session_max_days),
        idle_expires_at=now + timedelta(hours=s.refresh_idle_hours),
        ip_address=ip, user_agent=(user_agent or "")[:255] or None, mfa_verified=mfa_verified,
    )
    db.add(session)
    db.flush()
    refresh = _issue_refresh(db, session, now)
    user.last_login_at = now
    db.commit()
    return Tokens(create_access_token(user.id, session.id, org_id), refresh, session)


def _issue_refresh(db: Session, session: UserSession, now) -> str:
    token = new_opaque_token()
    db.add(RefreshToken(session_id=session.id, token_hash=hash_token(token), created_at=now,
                        expires_at=min(session.expires_at, session.idle_expires_at)))
    return token


def refresh(db: Session, token: str | None, ip: str | None) -> Tokens:
    if not token:
        raise unauthorized()
    now = utcnow()
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(token)).with_for_update())
    if row is None:
        raise unauthorized()
    session = db.scalar(select(UserSession).where(UserSession.id == row.session_id).with_for_update())
    if session is None:
        raise unauthorized()

    if row.used_at is not None:
        # A refresh token was presented twice: assume it was stolen and kill the session.
        if session.revoked_at is None:
            session.revoked_at, session.revoked_reason = now, "refresh_reuse"
        db.commit()
        audit.security_event("refresh_token_reuse", "high", org_id=session.organization_id,
                             user_id=session.user_id, ip=ip, details={"session_id": session.id})
        audit.record("auth.refresh", "denied", Actor(user_id=session.user_id, org_id=session.organization_id, ip=ip),
                     resource_type="session", resource_id=session.id, details={"reason": "token_reuse"})
        raise unauthorized()

    if row.expires_at <= now or not session.is_active(now):
        db.rollback()
        raise unauthorized()

    user = repo.get_user(db, session.user_id)
    membership = repo.get_membership_for_user(db, session.organization_id, session.user_id)
    org = db.get(Organization, session.organization_id)
    if (user is None or not user.is_active or membership is None or membership.status != "active"
            or org is None or org.status != "active"):
        session.revoked_at, session.revoked_reason = now, "access_lost"
        db.commit()
        raise unauthorized()

    s = get_settings()
    row.used_at = now
    session.last_seen_at = now
    session.idle_expires_at = min(session.expires_at, now + timedelta(hours=s.refresh_idle_hours))
    new_token = _issue_refresh(db, session, now)
    db.commit()
    return Tokens(create_access_token(user.id, session.id, session.organization_id), new_token, session)


def revoke_session(db: Session, session: UserSession, reason: str) -> None:
    if session.revoked_at is None:
        session.revoked_at, session.revoked_reason = utcnow(), reason
        db.commit()


def revoke_user_sessions(db: Session, user_id: str, reason: str, except_session_id: str | None = None) -> int:
    stmt = (update(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=utcnow(), revoked_reason=reason))
    if except_session_id:
        stmt = stmt.where(UserSession.id != except_session_id)
    result = db.execute(stmt)
    db.commit()
    return result.rowcount or 0


def change_password(db: Session, user: User, current: str, new: str, session_id: str, ip: str | None,
                    org_id: str) -> int:
    if not verify_password(user.password_hash, current):
        audit.record("auth.password_change", "failure", Actor(user_id=user.id, org_id=org_id, ip=ip),
                     details={"reason": "wrong_current"})
        raise AppError(400, "invalid_password", "La contraseña actual no es correcta.")
    if current == new:
        raise AppError(400, "weak_password", "La nueva contraseña debe ser distinta de la actual.")
    errors = password_policy_errors(new, user.email, user.full_name)
    if errors:
        raise AppError(400, "weak_password", "La nueva contraseña no cumple la política.", {"rules": errors})
    user.password_hash = hash_password(new)
    user.password_changed_at = utcnow()
    user.must_change_password = False
    db.commit()
    revoked = revoke_user_sessions(db, user.id, "password_changed", except_session_id=session_id)
    audit.record("auth.password_change", "success", Actor(user_id=user.id, org_id=org_id, ip=ip),
                 details={"other_sessions_revoked": revoked})
    return revoked


def active_membership(db: Session, org_id: str, user_id: str) -> Membership | None:
    m = repo.get_membership_for_user(db, org_id, user_id)
    return m if m is not None and m.status == "active" else None
