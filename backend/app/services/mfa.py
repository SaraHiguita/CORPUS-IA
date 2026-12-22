"""TOTP multi-factor authentication with replay protection and one-time recovery codes."""

from __future__ import annotations

import secrets
import time

import pyotp
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_field, encrypt_field
from app.core.errors import AppError
from app.core.security import constant_time_equals, hash_token, utcnow
from app.models import MfaRecoveryCode, User

ISSUER = "CORPUS AI"
_RC_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _aad(user: User, kind: str) -> str:
    return f"user:{user.id}:{kind}"


def begin_setup(db: Session, user: User) -> tuple[str, str]:
    if user.mfa_enabled:
        raise AppError(409, "mfa_already_enabled", "La verificación en dos pasos ya está activa.")
    secret = pyotp.random_base32()
    user.mfa_pending_secret_enc = encrypt_field(secret, _aad(user, "mfa_pending"))
    db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=ISSUER)
    return secret, uri


def _match_totp(secret: str, code: str, last_step: int | None) -> int | None:
    """Returns the matched time step, accepting one step of clock drift, and never a
    step already used (prevents replaying an observed code)."""
    code = code.strip().replace(" ", "")
    if not (len(code) == 6 and code.isdigit()):
        return None
    totp = pyotp.TOTP(secret)
    current = int(time.time()) // 30
    for step in (current - 1, current, current + 1):
        if last_step is not None and step <= last_step:
            continue
        if constant_time_equals(totp.generate_otp(step), code):
            return step
    return None


def enable(db: Session, user: User, code: str) -> list[str]:
    if user.mfa_enabled:
        raise AppError(409, "mfa_already_enabled", "La verificación en dos pasos ya está activa.")
    if not user.mfa_pending_secret_enc:
        raise AppError(400, "mfa_setup_missing", "Primero inicie la configuración.")
    secret = decrypt_field(user.mfa_pending_secret_enc, _aad(user, "mfa_pending"))
    step = _match_totp(secret, code, None)
    if step is None:
        raise AppError(400, "invalid_mfa_code", "El código no es correcto. Revise la hora de su dispositivo.")
    user.mfa_secret_enc = encrypt_field(secret, _aad(user, "mfa"))
    user.mfa_pending_secret_enc = None
    user.mfa_enabled = True
    user.mfa_last_step = step
    codes = _replace_recovery_codes(db, user)
    db.commit()
    return codes


def verify(db: Session, user: User, code: str) -> bool:
    """Accepts a TOTP code or an unused recovery code. Caller commits."""
    if not user.mfa_enabled or not user.mfa_secret_enc:
        return False
    secret = decrypt_field(user.mfa_secret_enc, _aad(user, "mfa"))
    step = _match_totp(secret, code, user.mfa_last_step)
    if step is not None:
        user.mfa_last_step = step
        return True
    normalized = "".join(ch for ch in code.upper() if ch.isalnum())
    if len(normalized) != 10:
        return False
    row = db.scalar(select(MfaRecoveryCode).where(
        MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.code_hash == hash_token(normalized),
        MfaRecoveryCode.used_at.is_(None)).with_for_update())
    if row is None:
        return False
    row.used_at = utcnow()
    return True


def disable(db: Session, user: User) -> None:
    user.mfa_enabled = False
    user.mfa_secret_enc = None
    user.mfa_pending_secret_enc = None
    user.mfa_last_step = None
    db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))


def regenerate_recovery_codes(db: Session, user: User) -> list[str]:
    codes = _replace_recovery_codes(db, user)
    db.commit()
    return codes


def remaining_recovery_codes(db: Session, user: User) -> int:
    return len(list(db.scalars(select(MfaRecoveryCode.id).where(
        MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.used_at.is_(None)))))


def _replace_recovery_codes(db: Session, user: User) -> list[str]:
    db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
    plain: list[str] = []
    for _ in range(10):
        raw = "".join(secrets.choice(_RC_ALPHABET) for _ in range(10))  # 50 bits
        db.add(MfaRecoveryCode(user_id=user.id, code_hash=hash_token(raw)))
        plain.append(f"{raw[:5]}-{raw[5:]}")
    return plain
