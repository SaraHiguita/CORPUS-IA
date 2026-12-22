from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth
from app.core.errors import AppError, not_found
from app.core.security import utcnow, verify_password
from app.db.session import get_db
from app.models import AuditLog, UserSession
from app.schemas.auth import (ActivityOut, MeOut, MfaCodeIn, MfaDisableIn, MfaSetupOut, OrgOut,
                              PasswordChangeIn, RecoveryCodesOut, SessionOut)
from app.schemas.common import Message
from app.services import audit, auth, mfa

router = APIRouter(prefix="/api/me", tags=["me"])


@router.get("", response_model=MeOut)
def me(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> MeOut:
    u = ctx.user
    return MeOut(
        id=u.id, email=u.email, full_name=u.full_name,
        organization=OrgOut(id=ctx.org.id, name=ctx.org.name, slug=ctx.org.slug,
                            default_classification=ctx.org.default_classification,
                            privacy_contact=ctx.org.privacy_contact),
        roles=sorted(ctx.role_keys), permissions=sorted(ctx.permissions),
        department=ctx.membership.department.name if ctx.membership.department else None,
        mfa_enabled=u.mfa_enabled,
        recovery_codes_left=mfa.remaining_recovery_codes(db, u) if u.mfa_enabled else 0,
        must_change_password=u.must_change_password, password_changed_at=u.password_changed_at,
        last_login_at=u.last_login_at,
    )


@router.post("/password", response_model=Message)
def change_password(body: PasswordChangeIn, ctx: AuthContext = Depends(get_auth),
                    db: Session = Depends(get_db)) -> Message:
    revoked = auth.change_password(db, ctx.user, body.current_password, body.new_password, ctx.session.id,
                                   ctx.ip, ctx.org.id)
    return Message(message=f"Contraseña actualizada. Se cerraron {revoked} sesiones en otros dispositivos.")


# ---------- sessions ----------

@router.get("/sessions", response_model=list[SessionOut])
def sessions(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> list[SessionOut]:
    now = utcnow()
    rows = db.scalars(select(UserSession).where(UserSession.user_id == ctx.user.id,
                                                UserSession.revoked_at.is_(None),
                                                UserSession.expires_at > now,
                                                UserSession.idle_expires_at > now)
                      .order_by(UserSession.last_seen_at.desc()))
    return [SessionOut(id=s.id, created_at=s.created_at, last_seen_at=s.last_seen_at, expires_at=s.expires_at,
                       ip_address=s.ip_address, user_agent=s.user_agent, mfa_verified=s.mfa_verified,
                       current=s.id == ctx.session.id) for s in rows]


@router.delete("/sessions/{session_id}", response_model=Message)
def revoke_session(session_id: str, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> Message:
    s = db.scalar(select(UserSession).where(UserSession.id == session_id, UserSession.user_id == ctx.user.id))
    if s is None:
        raise not_found("Sesión")
    auth.revoke_session(db, s, "user_revoked")
    audit.record("sessions.revoke", "success", ctx.actor(), resource_type="session", resource_id=s.id)
    return Message()


@router.post("/sessions/revoke-others", response_model=Message)
def revoke_others(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> Message:
    n = auth.revoke_user_sessions(db, ctx.user.id, "user_revoked_all", except_session_id=ctx.session.id)
    audit.record("sessions.revoke_others", "success", ctx.actor(), details={"count": n})
    return Message(message=f"Se cerraron {n} sesiones.")


# ---------- MFA ----------

@router.post("/mfa/setup", response_model=MfaSetupOut)
def mfa_setup(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> MfaSetupOut:
    secret, uri = mfa.begin_setup(db, ctx.user)
    audit.record("mfa.setup_started", "success", ctx.actor())
    return MfaSetupOut(secret=secret, otpauth_uri=uri)


@router.post("/mfa/enable", response_model=RecoveryCodesOut)
def mfa_enable(body: MfaCodeIn, ctx: AuthContext = Depends(get_auth),
               db: Session = Depends(get_db)) -> RecoveryCodesOut:
    codes = mfa.enable(db, ctx.user, body.code)
    revoked = auth.revoke_user_sessions(db, ctx.user.id, "mfa_enabled", except_session_id=ctx.session.id)
    audit.record("mfa.enabled", "success", ctx.actor(), details={"other_sessions_revoked": revoked})
    return RecoveryCodesOut(recovery_codes=codes)


@router.post("/mfa/disable", response_model=Message)
def mfa_disable(body: MfaDisableIn, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> Message:
    if not ctx.user.mfa_enabled:
        raise AppError(409, "mfa_not_enabled", "La verificación en dos pasos no está activa.")
    if not verify_password(ctx.user.password_hash, body.password) or not mfa.verify(db, ctx.user, body.code):
        db.rollback()
        audit.record("mfa.disable", "failure", ctx.actor())
        raise AppError(400, "invalid_credentials", "La contraseña o el código no son correctos.")
    mfa.disable(db, ctx.user)
    db.commit()
    audit.record("mfa.disabled", "success", ctx.actor())
    audit.security_event("mfa_disabled", "medium", org_id=ctx.org.id, user_id=ctx.user.id, ip=ctx.ip)
    return Message()


@router.post("/mfa/recovery-codes", response_model=RecoveryCodesOut)
def mfa_recovery(body: MfaCodeIn, ctx: AuthContext = Depends(get_auth),
                 db: Session = Depends(get_db)) -> RecoveryCodesOut:
    if not mfa.verify(db, ctx.user, body.code):
        db.rollback()
        raise AppError(400, "invalid_mfa_code", "El código no es correcto.")
    codes = mfa.regenerate_recovery_codes(db, ctx.user)
    audit.record("mfa.recovery_codes_regenerated", "success", ctx.actor())
    return RecoveryCodesOut(recovery_codes=codes)


# ---------- own activity (data-subject right to consult activity) ----------

@router.get("/activity", response_model=list[ActivityOut])
def activity(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> list[ActivityOut]:
    rows = db.scalars(select(AuditLog).where(AuditLog.actor_user_id == ctx.user.id)
                      .order_by(AuditLog.id.desc()).limit(100))
    return [ActivityOut.model_validate(r) for r in rows]
