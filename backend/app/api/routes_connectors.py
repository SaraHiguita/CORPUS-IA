"""Meeting platform connectors (phase 7). The organization, the person and the session come from
the authenticated context; the OAuth state is checked against all three."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import connectors as registry
from app.api.deps import AuthContext, require
from app.core.errors import AppError
from app.db.session import get_db
from app.meetings import analysis, jobs
from app.models.connectors import PROVIDERS
from app.schemas.common import Message
from app.schemas.connectors import (AdminConnectorIn, AdminConnectorOut, ArtifactOut, AuthorizeOut, CapabilitiesOut,
                                    CheckOut, CompleteIn, CompleteOut, ConnectionOut, ConnectorOut, ImportIn, ImportOut,
                                    Provider, RemoteMeetingOut, SetupOut)
from app.services import connectors as svc

router = APIRouter(prefix="/api/connectors", tags=["connectors"])
admin = APIRouter(prefix="/api/admin/connectors", tags=["admin"])

USE = require("meetings:use")
MANAGE = require("integrations:manage")


def _caps(adapter) -> CapabilitiesOut:
    c = adapter.capabilities
    return CapabilitiesOut(list_meetings=c.list_meetings, transcript=c.transcript, recording=c.recording,
                           participants=c.participants, live=c.live, live_reason=c.live_reason,
                           recording_reason=c.recording_reason)


@router.get("", response_model=list[ConnectorOut])
def list_connectors(ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    actor = ctx.actor_ctx()
    out = []
    for provider in PROVIDERS:
        adapter = registry.get(provider)
        row = svc.connector_row(db, ctx.org.id, provider)
        conn = svc.connection(db, actor, row)
        out.append(ConnectorOut(
            provider=provider, name=adapter.name, available=bool(row and row.enabled and svc.configured(row)),
            import_recordings=bool(row and row.import_recordings and adapter.capabilities.recording),
            capabilities=_caps(adapter),
            connection=ConnectionOut(status=conn.status, account=svc.account_of(conn), connected_at=conn.created_at,
                                     last_used_at=conn.last_used_at, last_error_code=conn.last_error_code)
            if conn else None,
            verified=bool(row and (row.last_success_at or row.last_check_ok))))
    return out


@router.post("/{provider}/authorize", response_model=AuthorizeOut)
def authorize(provider: Provider, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    return AuthorizeOut(url=svc.begin(db, ctx.actor_ctx(), ctx.session.id, provider))


@router.post("/oauth/complete", response_model=CompleteOut)
def complete(body: CompleteIn, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    conn = svc.complete(db, ctx.actor_ctx(), ctx.session.id, body.state, body.code, body.error)
    return CompleteOut(provider=conn.provider, account=svc.account_of(conn))


@router.delete("/{provider}/connection", response_model=Message)
def disconnect(provider: Provider, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    revoked = svc.disconnect(db, ctx.actor_ctx(), provider)
    return Message(message="Cuenta desconectada." if revoked else
                   "Cuenta desconectada en CORPUS. La plataforma no confirmó la revocación: puede retirar el "
                   "acceso de la aplicación desde la configuración de su cuenta.")


@router.get("/{provider}/meetings", response_model=list[RemoteMeetingOut])
def remote_meetings(provider: Provider, days: int = Query(default=30, ge=1, le=90), ctx: AuthContext = Depends(USE),
                    db: Session = Depends(get_db)):
    items = svc.remote_meetings(db, ctx.actor_ctx(), provider, days)
    return [RemoteMeetingOut(ref=m.ref, title=m.title, start=m.start, end=m.end,
                             artifacts=None if m.artifacts is None else
                             [ArtifactOut(**a.__dict__) for a in m.artifacts]) for m in items]


@router.get("/{provider}/artifacts", response_model=list[ArtifactOut])
def remote_artifacts(provider: Provider, ref: str = Query(min_length=1, max_length=2000),
                     ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    return [ArtifactOut(**a.__dict__) for a in svc.remote_artifacts(db, ctx.actor_ctx(), provider, ref)]


@router.post("/{provider}/import", response_model=ImportOut, status_code=201)
def import_artifact(provider: Provider, body: ImportIn, ctx: AuthContext = Depends(USE),
                    db: Session = Depends(get_db)):
    actor = ctx.actor_ctx()
    m, job = svc.import_artifact(db, actor, provider, ref=body.ref, artifact_id=body.artifact_id, kind=body.kind,
                                 title=body.title, scheduled_at=body.scheduled_at,
                                 classification=body.classification, language=body.language, scopes=body.scopes,
                                 method=body.method, note=body.note)
    warning = None
    if job is not None:
        jobs.submit(job.id)
    elif body.analyze:
        if "analisis_ia" not in body.scopes or "ai:use" not in ctx.permissions:
            warning = "La transcripción se importó. El análisis con IA no se inició porque no se declaró ese consentimiento o no tiene permiso para usar la IA."
        else:
            try:
                analysis.request(db, actor, m.id)
            except AppError as exc:
                warning = f"La transcripción se importó, pero el análisis no se inició: {exc.message}"
    db.commit()
    db.expire_all()
    return ImportOut(meeting_id=m.id, warning=warning)


# ---------------------------------------------------------------- administration

def _admin_out(db: Session, provider: str, row) -> AdminConnectorOut:
    adapter = registry.get(provider)
    return AdminConnectorOut(
        provider=provider, name=adapter.name, enabled=bool(row and row.enabled), configured=svc.configured(row),
        client_id=row.client_id if row else None, has_secret=bool(row and row.client_secret_enc),
        tenant=row.tenant if row else None, import_recordings=bool(row and row.import_recordings),
        redirect_uri=svc.redirect_uri(), capabilities=_caps(adapter), setup=SetupOut(**adapter.setup),
        active_connections=svc.connection_counts(db, row) if row else 0,
        last_check_at=row.last_check_at if row else None, last_check_ok=row.last_check_ok if row else None,
        last_error_code=row.last_error_code if row else None, last_success_at=row.last_success_at if row else None,
        updated_at=row.updated_at if row else None)


@admin.get("", response_model=list[AdminConnectorOut])
def admin_list(ctx: AuthContext = Depends(MANAGE), db: Session = Depends(get_db)):
    return [_admin_out(db, p, svc.connector_row(db, ctx.org.id, p)) for p in PROVIDERS]


@admin.patch("/{provider}", response_model=AdminConnectorOut)
def admin_update(provider: Provider, body: AdminConnectorIn, ctx: AuthContext = Depends(MANAGE),
                 db: Session = Depends(get_db)):
    row = svc.update_config(db, ctx.actor_ctx(), provider, body.model_dump(exclude_unset=True))
    return _admin_out(db, provider, row)


@admin.post("/{provider}/check", response_model=CheckOut)
def admin_check(provider: Provider, ctx: AuthContext = Depends(require("integrations:manage", "meetings:use")),
                db: Session = Depends(get_db)):
    return CheckOut(**svc.check(db, ctx.actor_ctx(), provider))
