"""Data-subject rights (Ley 1581 de 2012, phase 8).

- ``export_my_data``: what CORPUS AI stores about the signed-in person in the current organization,
  as JSON (consultar datos almacenados / historial de actividad / permisos / autorizaciones).
- Privacy requests (consulta, corrección, eliminación, revocación…) are registered with a due date
  and handled by people holding ``privacy:manage``. Requests are not executed automatically:
  whoever resolves them uses the existing tools (deleting documents, conversations, meetings…) and
  documents the answer. The legal terms used for the due date are an aid, not legal advice: weekends
  are skipped but public holidays are not known to the system.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_field, encrypt_field
from app.core.errors import AppError, not_found
from app.core.ratelimit import limiter
from app.core.security import utcnow
from app.models import (AgentExecution, AuditLog, Conversation, Dataset, Document, Meeting, MeetingConnection,
                        Membership, PrivacyRequest, User, UserSession)
from app.repositories import identity as repo
from app.services import audit
from app.services.organizations import ActorCtx

# Business days to answer (Ley 1581, arts. 14 y 15): consultas 10, reclamos 15.
DUE_BUSINESS_DAYS = {"consulta": 10, "correccion": 15, "eliminacion": 15, "revocacion": 15, "otro": 15}
MAX_TEXT = 4000


def add_business_days(start: datetime, days: int) -> datetime:
    d = start
    while days > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days -= 1
    return d


def _aad(r: PrivacyRequest, purpose: str) -> str:
    return f"privacy:{r.organization_id}:{r.id}:{purpose}"


def detail_of(r: PrivacyRequest) -> str:
    return decrypt_field(r.detail_enc, _aad(r, "detail"))


def response_of(r: PrivacyRequest) -> str | None:
    return None if r.response_enc is None else decrypt_field(r.response_enc, _aad(r, "response"))


def _text(value: str | None, required: bool, what: str) -> str | None:
    value = (value or "").strip()
    if required and not value:
        raise AppError(422, "text_required", f"Escriba {what}.")
    if len(value) > MAX_TEXT:
        raise AppError(422, "text_too_long", f"El texto supera {MAX_TEXT} caracteres.")
    return value or None


def create_request(db: Session, ctx: ActorCtx, kind: str, detail: str) -> PrivacyRequest:
    detail = _text(detail, True, "el detalle de la solicitud")
    if not limiter.hit(f"privacy:{ctx.user_id}", 10, 86_400):
        raise AppError(429, "rate_limited", "Ha registrado demasiadas solicitudes hoy.")
    now = utcnow()
    r = PrivacyRequest(organization_id=ctx.org_id, user_id=ctx.user_id, kind=kind, detail_enc="",
                       status="recibida", due_at=add_business_days(now, DUE_BUSINESS_DAYS[kind]))
    db.add(r)
    db.flush()
    r.detail_enc = encrypt_field(detail, _aad(r, "detail"))
    db.commit()
    audit.record("privacy.request", "success", ctx.actor(), resource_type="privacy_request", resource_id=r.id,
                 details={"kind": kind})
    return r


def my_requests(db: Session, ctx: ActorCtx) -> list[PrivacyRequest]:
    return list(db.scalars(select(PrivacyRequest).where(PrivacyRequest.organization_id == ctx.org_id,
                                                        PrivacyRequest.user_id == ctx.user_id)
                           .order_by(PrivacyRequest.created_at.desc())))


def all_requests(db: Session, ctx: ActorCtx) -> list[PrivacyRequest]:
    return list(db.scalars(select(PrivacyRequest).where(PrivacyRequest.organization_id == ctx.org_id)
                           .order_by(PrivacyRequest.created_at.desc()).limit(500)))


def resolve(db: Session, ctx: ActorCtx, request_id: str, status: str, response: str | None) -> PrivacyRequest:
    r = db.get(PrivacyRequest, request_id)
    if r is None or r.organization_id != ctx.org_id:
        raise not_found("Solicitud")
    if r.status in ("resuelta", "rechazada"):
        raise AppError(409, "request_closed", "La solicitud ya fue respondida.")
    text = _text(response, status in ("resuelta", "rechazada"), "la respuesta a la persona")
    r.status = status
    if text:
        r.response_enc = encrypt_field(text, _aad(r, "response"))
    if status in ("resuelta", "rechazada"):
        r.resolved_by, r.resolved_at = ctx.user_id, utcnow()
    db.commit()
    audit.record("privacy.resolve", "success", ctx.actor(), resource_type="privacy_request", resource_id=r.id,
                 details={"status": status, "kind": r.kind, "late": bool(r.resolved_at and r.resolved_at > r.due_at)})
    return r


def export_my_data(db: Session, ctx: ActorCtx) -> dict:
    """Everything stored about the person in this organization, readable. File contents are not
    included (they can be downloaded one by one); secrets and hashes are never included."""
    from app.services import chat, meetings
    user = db.get(User, ctx.user_id)
    m = db.get(Membership, ctx.membership_id)
    now = utcnow()
    org = ctx.org_id
    convs = list(db.scalars(select(Conversation).where(Conversation.organization_id == org,
                                                       Conversation.user_id == user.id)))
    data = {
        "generated_at": now.isoformat(),
        "notice": "Copia de los datos personales que CORPUS AI conserva sobre usted en esta organización.",
        "profile": {"email": user.email, "full_name": user.full_name, "created_at": user.created_at,
                    "last_login_at": user.last_login_at, "mfa_enabled": user.mfa_enabled,
                    "password_changed_at": user.password_changed_at},
        "membership": {"status": m.status, "roles": sorted(r.key for r in m.roles),
                       "permissions": sorted(repo.permission_keys(m)),
                       "department": m.department.name if m.department else None, "since": m.created_at},
        "sessions": [{"created_at": s.created_at, "last_seen_at": s.last_seen_at, "ip_address": s.ip_address,
                      "user_agent": s.user_agent, "revoked_at": s.revoked_at, "revoked_reason": s.revoked_reason}
                     for s in db.scalars(select(UserSession).where(UserSession.user_id == user.id,
                                                                   UserSession.organization_id == org)
                                         .order_by(UserSession.created_at.desc()).limit(200))],
        "activity": [{"at": a.created_at, "action": a.action, "outcome": a.outcome, "resource_type": a.resource_type,
                      "resource_id": a.resource_id, "ip_address": a.ip_address}
                     for a in db.scalars(select(AuditLog).where(AuditLog.actor_user_id == user.id,
                                                                AuditLog.organization_id == org)
                                         .order_by(AuditLog.id.desc()).limit(2000))],
        "conversations": [{"title": chat.title_of(c), "created_at": c.created_at,
                           "messages": [{"role": x["role"], "created_at": x["created_at"], "text": x.get("text")}
                                        for x in chat.display_messages(c)]} for c in convs],
        "documents": [{"title": d.title, "classification": d.classification, "uploaded_at": d.created_at}
                      for d in db.scalars(select(Document).where(Document.organization_id == org,
                                                                 Document.uploaded_by == user.id))],
        "datasets": [{"title": d.title, "classification": d.classification, "uploaded_at": d.created_at}
                     for d in db.scalars(select(Dataset).where(Dataset.organization_id == org,
                                                               Dataset.uploaded_by == user.id))],
        "meetings_owned": [{"title": meetings.title_of(x), "status": x.status, "created_at": x.created_at}
                           for x in db.scalars(select(Meeting).where(Meeting.organization_id == org,
                                                                     Meeting.owner_id == user.id))],
        "agent_tasks": [{"status": e.status, "created_at": e.created_at}
                        for e in db.scalars(select(AgentExecution).where(AgentExecution.organization_id == org,
                                                                         AgentExecution.user_id == user.id))],
        "integrations": [{"provider": c.provider, "status": c.status, "connected_at": c.created_at,
                          "scopes": c.scopes}
                         for c in db.scalars(select(MeetingConnection).where(MeetingConnection.organization_id == org,
                                                                             MeetingConnection.user_id == user.id))],
        "privacy_requests": [{"kind": r.kind, "status": r.status, "created_at": r.created_at, "due_at": r.due_at,
                              "detail": detail_of(r), "response": response_of(r)} for r in my_requests(db, ctx)],
    }
    audit.record("privacy.export", "success", ctx.actor(), details={"conversations": len(convs)})
    return data
