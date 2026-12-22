"""Security center, incident management and privacy requests (phase 8).
Everything is scoped to the organization of the session; permissions are checked here, never taken
from the client."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth, require
from app.core.errors import AppError
from app.core.ratelimit import limiter
from app.core.security import utcnow
from app.db.session import get_db
from app.models import Membership, PrivacyRequest, SecurityIncident, User, UserSession
from app.schemas.security import (ActiveSessionOut, ContainmentIn, DetectionOut, EntryOut, IncidentCreateIn,
                                  IncidentOut, IncidentSummaryOut, IncidentUpdateIn, NoteIn, PrivacyRequestIn,
                                  PrivacyRequestOut, PrivacyResolveIn, StatusIn)
from app.services import privacy, security

router = APIRouter(prefix="/api/admin/security", tags=["security"])
me = APIRouter(prefix="/api/me", tags=["privacy"])
privacy_admin = APIRouter(prefix="/api/admin/privacy-requests", tags=["privacy"])

READ = require("security:read")
MANAGE = require("security:manage")


def _names(db: Session, ids: set[str | None]) -> dict[str, str]:
    ids = {i for i in ids if i}
    return dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).all()) if ids else {}


def _summary(inc: SecurityIncident, names: dict[str, str]) -> IncidentSummaryOut:
    return IncidentSummaryOut(id=inc.id, number=inc.number, title=security.dec(inc, "title", inc.title_enc) or "",
                              category=inc.category, severity=inc.severity, status=inc.status,
                              personal_data=inc.personal_data, detected_at=inc.detected_at,
                              contained_at=inc.contained_at, closed_at=inc.closed_at, updated_at=inc.updated_at,
                              owner_name=names.get(inc.owner_id))


def _full(db: Session, inc: SecurityIncident) -> IncidentOut:
    rows = security.entries(db, inc)
    names = _names(db, {inc.owner_id} | {e.author_id for e in rows})
    base = _summary(inc, names).model_dump()
    return IncidentOut(
        **base, description=security.dec(inc, "description", inc.description_enc), recovered_at=inc.recovered_at,
        notification_required=inc.notification_required, notified_at=inc.notified_at,
        root_cause=security.dec(inc, "root_cause", inc.root_cause_enc),
        corrective=security.dec(inc, "corrective", inc.corrective_enc),
        verification=security.dec(inc, "verification", inc.verification_enc), verified_at=inc.verified_at,
        related_events=inc.related_events or [],
        missing_to_close=[] if inc.status == "cerrado" else security._closing_problems(inc),
        entries=[EntryOut(id=e.id, created_at=e.created_at, kind=e.kind, author_name=names.get(e.author_id),
                          text=security.entry_text(e), details=e.details) for e in rows])


# --------------------------------------------------------------------------------- security center

@router.get("/overview")
def overview(ctx: AuthContext = Depends(READ), db: Session = Depends(get_db)) -> dict:
    return security.overview(db, ctx.actor_ctx())


@router.post("/audit-chain/verify")
def verify_chain(ctx: AuthContext = Depends(MANAGE), db: Session = Depends(get_db)) -> dict:
    if not limiter.hit(f"chain:{ctx.org.id}", 6, 3600):
        raise AppError(429, "rate_limited", "Espere antes de volver a verificar la cadena.")
    res = security.audit_chain_status(db, refresh=True)
    from app.services import audit
    audit.record("security.audit_chain_verify", "success", ctx.actor(), details={"ok": res["ok"]})
    return res


@router.post("/detection/run", response_model=DetectionOut)
def run_detection(ctx: AuthContext = Depends(MANAGE), db: Session = Depends(get_db)):
    if not limiter.hit(f"detect:{ctx.org.id}", 12, 3600):
        raise AppError(429, "rate_limited", "Espere antes de volver a ejecutar la detección.")
    from app.services import audit
    n = security.run_detection(db)
    audit.record("security.detection_run", "success", ctx.actor(), details={"raised": n})
    return DetectionOut(raised=n)


@router.get("/sessions", response_model=list[ActiveSessionOut])
def active_sessions(ctx: AuthContext = Depends(READ), db: Session = Depends(get_db)):
    now = utcnow()
    rows = db.execute(select(UserSession, User, Membership.id)
                      .join(User, User.id == UserSession.user_id)
                      .outerjoin(Membership, (Membership.user_id == UserSession.user_id)
                                 & (Membership.organization_id == ctx.org.id))
                      .where(UserSession.organization_id == ctx.org.id, UserSession.revoked_at.is_(None),
                             UserSession.expires_at > now, UserSession.idle_expires_at > now)
                      .order_by(UserSession.last_seen_at.desc()).limit(500)).all()
    return [ActiveSessionOut(id=s.id, membership_id=mid, user_name=u.full_name, email=u.email,
                             created_at=s.created_at, last_seen_at=s.last_seen_at, ip_address=s.ip_address,
                             user_agent=s.user_agent, mfa_verified=s.mfa_verified) for s, u, mid in rows]


# ----------------------------------------------------------------------------------------- incidents

@router.get("/incidents", response_model=list[IncidentSummaryOut])
def list_incidents(ctx: AuthContext = Depends(READ), db: Session = Depends(get_db),
                   status: str | None = Query(None, max_length=20)):
    rows = security.list_incidents(db, ctx.actor_ctx(), status)
    names = _names(db, {r.owner_id for r in rows})
    return [_summary(r, names) for r in rows]


@router.post("/incidents", response_model=IncidentOut, status_code=201)
def create_incident(body: IncidentCreateIn, ctx: AuthContext = Depends(MANAGE), db: Session = Depends(get_db)):
    inc = security.create_incident(db, ctx.actor_ctx(), title=body.title, description=body.description,
                                   category=body.category, severity=body.severity, personal_data=body.personal_data,
                                   related_events=body.related_events, detected_at=body.detected_at)
    return _full(db, inc)


@router.get("/incidents/{incident_id}", response_model=IncidentOut)
def get_incident(incident_id: str, ctx: AuthContext = Depends(READ), db: Session = Depends(get_db)):
    return _full(db, security.get_incident(db, ctx.actor_ctx(), incident_id))


@router.patch("/incidents/{incident_id}", response_model=IncidentOut)
def update_incident(incident_id: str, body: IncidentUpdateIn, ctx: AuthContext = Depends(MANAGE),
                    db: Session = Depends(get_db)):
    inc = security.update_incident(db, ctx.actor_ctx(), incident_id, body.model_dump(exclude_unset=True))
    return _full(db, inc)


@router.post("/incidents/{incident_id}/status", response_model=IncidentOut)
def change_status(incident_id: str, body: StatusIn, ctx: AuthContext = Depends(MANAGE),
                  db: Session = Depends(get_db)):
    return _full(db, security.change_status(db, ctx.actor_ctx(), incident_id, body.status, body.note))


@router.post("/incidents/{incident_id}/notes", response_model=IncidentOut)
def add_note(incident_id: str, body: NoteIn, ctx: AuthContext = Depends(MANAGE), db: Session = Depends(get_db)):
    return _full(db, security.add_note(db, ctx.actor_ctx(), incident_id, body.kind, body.text))


@router.post("/incidents/{incident_id}/containment", response_model=IncidentOut)
def contain(incident_id: str, body: ContainmentIn, ctx: AuthContext = Depends(MANAGE),
            db: Session = Depends(get_db)):
    security.contain(db, ctx.actor_ctx(), incident_id, body.action, body.membership_id, body.note)
    db.expire_all()
    return _full(db, security.get_incident(db, ctx.actor_ctx(), incident_id))


# ------------------------------------------------------------------------------------------- privacy

def _req_out(r: PrivacyRequest, users: dict | None = None) -> PrivacyRequestOut:
    u = (users or {}).get(r.user_id)
    return PrivacyRequestOut(id=r.id, kind=r.kind, status=r.status, detail=privacy.detail_of(r),
                             response=privacy.response_of(r), created_at=r.created_at, due_at=r.due_at,
                             resolved_at=r.resolved_at,
                             overdue=r.resolved_at is None and r.due_at < utcnow(),
                             requester_name=u.full_name if u else None, requester_email=u.email if u else None)


@me.get("/data-export")
def data_export(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    if not limiter.hit(f"export:{ctx.user.id}", 5, 3600):
        raise AppError(429, "rate_limited", "Ha descargado sus datos varias veces; espere un momento.")
    data = privacy.export_my_data(db, ctx.actor_ctx())
    return JSONResponse(content=jsonable_encoder(data),
                        headers={"Content-Disposition": 'attachment; filename="mis-datos-corpus-ai.json"'})


@me.get("/privacy-requests", response_model=list[PrivacyRequestOut])
def my_requests(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    return [_req_out(r) for r in privacy.my_requests(db, ctx.actor_ctx())]


@me.post("/privacy-requests", response_model=PrivacyRequestOut, status_code=201)
def create_request(body: PrivacyRequestIn, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    return _req_out(privacy.create_request(db, ctx.actor_ctx(), body.kind, body.detail))


@privacy_admin.get("", response_model=list[PrivacyRequestOut])
def all_requests(ctx: AuthContext = Depends(require("privacy:manage")), db: Session = Depends(get_db)):
    rows = privacy.all_requests(db, ctx.actor_ctx())
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_({r.user_id for r in rows})))} if rows else {}
    return [_req_out(r, users) for r in rows]


@privacy_admin.patch("/{request_id}", response_model=PrivacyRequestOut)
def resolve_request(request_id: str, body: PrivacyResolveIn, ctx: AuthContext = Depends(require("privacy:manage")),
                    db: Session = Depends(get_db)):
    r = privacy.resolve(db, ctx.actor_ctx(), request_id, body.status, body.response)
    u = db.get(User, r.user_id)
    return _req_out(r, {u.id: u})
