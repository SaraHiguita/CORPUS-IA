"""Audit trail and security events.

Entries are written in their own short transaction so that failed or denied
operations are recorded even when the main transaction rolls back. Sensitive keys
are stripped from ``details`` before storage.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import utcnow
from app.db.session import get_sessionmaker
from app.models import AuditLog, SecurityEvent

log = logging.getLogger("corpus.audit")
GENESIS = "0" * 64
_SENSITIVE = ("password", "token", "secret", "otp", "mfa_code", "recovery_code", "api_key",
              "private_key", "authorization", "cookie")


def _clean(details: dict | None) -> dict | None:
    if not details:
        return None
    out = {}
    for k, v in details.items():
        if any(s in k.lower() for s in _SENSITIVE):
            continue
        if isinstance(v, (str, int, bool)) or v is None:
            out[k] = v if not isinstance(v, str) else v[:300]
        elif isinstance(v, list):
            out[k] = [str(i)[:100] for i in v[:50]]
        else:
            out[k] = str(v)[:300]
    return out or None


def _row_payload(e: AuditLog) -> str:
    return json.dumps({
        "created_at": e.created_at.isoformat(timespec="microseconds"),
        "organization_id": e.organization_id, "actor_type": e.actor_type, "actor_user_id": e.actor_user_id,
        "action": e.action, "resource_type": e.resource_type, "resource_id": e.resource_id,
        "outcome": e.outcome, "ip_address": e.ip_address, "details": e.details,
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _hash(prev: str, payload: str) -> str:
    return hashlib.sha256((prev + payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Actor:
    user_id: str | None = None
    org_id: str | None = None
    ip: str | None = None
    actor_type: str = "user"


def record(action: str, outcome: str, actor: Actor, *, resource_type: str | None = None,
           resource_id: str | None = None, details: dict | None = None, org_id: str | None = None) -> None:
    db = get_sessionmaker()()
    try:
        with db.begin():
            last = db.execute(select(AuditLog.row_hash).order_by(AuditLog.id.desc()).limit(1)
                              .with_for_update()).scalar_one_or_none()
            entry = AuditLog(
                created_at=utcnow(), organization_id=org_id if org_id is not None else actor.org_id,
                actor_type=actor.actor_type, actor_user_id=actor.user_id, action=action,
                resource_type=resource_type, resource_id=resource_id, outcome=outcome,
                ip_address=actor.ip, details=_clean(details), prev_hash=last or GENESIS, row_hash="",
            )
            entry.row_hash = _hash(entry.prev_hash, _row_payload(entry))
            db.add(entry)
    except Exception:
        # Auditing must never be silently lost: surface it in the server log (no payload).
        log.exception("audit write failed action=%s outcome=%s", action, outcome)
        raise
    finally:
        db.close()


def security_event(event_type: str, severity: str, *, org_id: str | None = None, user_id: str | None = None,
                   ip: str | None = None, details: dict | None = None) -> None:
    db = get_sessionmaker()()
    try:
        with db.begin():
            db.add(SecurityEvent(created_at=utcnow(), organization_id=org_id, user_id=user_id,
                                 event_type=event_type, severity=severity, ip_address=ip, details=_clean(details)))
    finally:
        db.close()
    log.warning("security_event type=%s severity=%s org=%s", event_type, severity, org_id)


def verify_audit_chain(db: Session) -> tuple[bool, int | None]:
    """Recomputes the chain. Returns (ok, first_broken_id)."""
    prev = GENESIS
    for e in db.scalars(select(AuditLog).order_by(AuditLog.id)).yield_per(500):
        if e.prev_hash != prev or e.row_hash != _hash(prev, _row_payload(e)):
            return False, e.id
        prev = e.row_hash
    return True, None
