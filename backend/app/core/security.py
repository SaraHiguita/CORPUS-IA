"""Password hashing, password policy, JWT and opaque tokens."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings

_hasher = PasswordHasher()  # Argon2id, RFC 9106 low-memory profile
# Used to keep response time equal when the account does not exist.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(24))

_COMMON_PASSWORDS = {
    "password", "password123", "123456789012", "qwertyuiop12", "contraseña123",
    "contrasena123", "administrador", "admin123456", "bienvenido123", "corpusai2026",
    "colombia2026", "1234567890ab", "letmein12345", "iloveyou1234",
}


def utcnow() -> datetime:
    """Naive UTC datetime, the format stored in MySQL DATETIME columns."""
    return datetime.now(UTC).replace(tzinfo=None)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def burn_password_check(password: str) -> None:
    """Spend the same time as a real verification (anti user-enumeration)."""
    verify_password(None, password)


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def password_policy_errors(password: str, email: str = "", full_name: str = "") -> list[str]:
    errors: list[str] = []
    if len(password) < 12:
        errors.append("Debe tener al menos 12 caracteres.")
    if len(password) > 128:
        errors.append("No puede superar 128 caracteres.")
    classes = sum([
        any(c.islower() for c in password),
        any(c.isupper() for c in password),
        any(c.isdigit() for c in password),
        any(not c.isalnum() for c in password),
    ])
    if classes < 3:
        errors.append("Debe combinar al menos tres de: minúsculas, mayúsculas, números y símbolos.")
    low = password.lower()
    if low in _COMMON_PASSWORDS:
        errors.append("Es una contraseña demasiado común.")
    local = email.split("@")[0].lower()
    if len(local) >= 4 and local in low:
        errors.append("No debe contener su correo.")
    for part in full_name.lower().split():
        if len(part) >= 4 and part in low:
            errors.append("No debe contener su nombre.")
            break
    return errors


def generate_temporary_password() -> str:
    # 20 chars from a safe alphabet + guaranteed classes; meets the policy.
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    core = "".join(secrets.choice(alphabet) for _ in range(17))
    return core + secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") + secrets.choice("23456789") + "-"


# ---------- opaque tokens ----------

def new_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


# ---------- JWT ----------

@dataclass(frozen=True)
class AccessClaims:
    user_id: str
    session_id: str
    org_id: str


def _encode(payload: dict, minutes: int) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    payload = {
        **payload,
        "iss": s.jwt_issuer,
        "aud": s.jwt_audience,
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=minutes),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, s.jwt_secret.get_secret_value(), algorithm="HS256")


def _decode(token: str, purpose: str) -> dict:
    s = get_settings()
    data = jwt.decode(
        token,
        s.jwt_secret.get_secret_value(),
        algorithms=["HS256"],
        audience=s.jwt_audience,
        issuer=s.jwt_issuer,
        options={"require": ["exp", "iat", "iss", "aud", "sub", "jti", "pur"]},
    )
    if data.get("pur") != purpose:
        raise jwt.InvalidTokenError("wrong token purpose")
    return data


def create_access_token(user_id: str, session_id: str, org_id: str) -> str:
    s = get_settings()
    return _encode({"sub": user_id, "sid": session_id, "org": org_id, "pur": "access"},
                   s.access_token_minutes)


def decode_access_token(token: str) -> AccessClaims:
    data = _decode(token, "access")
    sid, org = data.get("sid"), data.get("org")
    if not isinstance(sid, str) or not isinstance(org, str):
        raise jwt.InvalidTokenError("missing claims")
    return AccessClaims(user_id=data["sub"], session_id=sid, org_id=org)


def create_mfa_challenge(user_id: str, org_id: str) -> str:
    s = get_settings()
    return _encode({"sub": user_id, "org": org_id, "pur": "mfa"}, s.mfa_challenge_minutes)


def decode_mfa_challenge(token: str) -> tuple[str, str, str]:
    data = _decode(token, "mfa")
    return data["sub"], str(data.get("org", "")), data["jti"]
