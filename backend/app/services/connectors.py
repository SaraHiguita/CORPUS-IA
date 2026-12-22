"""Meeting platform connectors (phase 7): configuration, per-person authorization and import.

Rules enforced here (never in the browser):
- Only an administrator with ``integrations:manage`` configures the organization's OAuth app. The
  client secret is encrypted, write-only and never returned; changing the app invalidates every
  person's connection made with the previous one.
- Each person authorizes their own account (authorization code + PKCE, state bound to the person,
  the organization and the session, single use, 10 minutes). Tokens are encrypted and only used
  for that person; nobody else can list or import through them.
- Importing creates a meeting owned by the person, with a consent declaration that covers what
  is imported, and then uses the same pipeline as a manual upload (Phase 6).
- Nothing pretends to work: a platform call either really happens or fails with a stable error;
  ``last_success_at`` and ``last_check_*`` only change after real platform responses.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import connectors as registry
from app.connectors.base import AppConfig, RemoteArtifact, RemoteMeeting, TokenSet, pkce_pair
from app.connectors.http import ConnectorError
from app.core.config import get_settings
from app.core.crypto import decrypt_field, encrypt_field
from app.core.errors import AppError, not_found
from app.core.ratelimit import limiter
from app.core.security import utcnow
from app.meetings import transcripts
from app.models import ConnectorOAuthState, Meeting, MeetingConnection, MeetingConnector, MeetingImport, MeetingJob
from app.models.connectors import PROVIDERS
from app.services import audit, meetings
from app.services.organizations import ActorCtx

STATE_MINUTES = 10
CLIENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]{3,199}$")
TENANT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,99}$")


class ConnectorConfigError(AppError):
    pass


def _err(status: int, code: str, message: str, details: dict | None = None) -> ConnectorConfigError:
    return ConnectorConfigError(status, code, message, details)


def redirect_uri() -> str:
    return get_settings().public_app_url.rstrip("/") + "/integraciones/callback"


def _adapter(provider: str):
    adapter = registry.get(provider)
    if adapter is None or provider not in PROVIDERS:
        raise not_found("Integración")
    return adapter


# ---------------------------------------------------------------- encryption

def _aad(org_id: str, owner: str, purpose: str) -> str:
    return f"connector:{org_id}:{owner}:{purpose}"


def _secret(row: MeetingConnector) -> str | None:
    if not row.client_secret_enc:
        return None
    return decrypt_field(row.client_secret_enc, _aad(row.organization_id, row.provider, "client-secret"))


def _conn_enc(c: MeetingConnection, purpose: str, value: str) -> str:
    return encrypt_field(value, _aad(c.organization_id, c.id, purpose))


def _conn_dec(c: MeetingConnection, purpose: str, stored: str | None) -> str | None:
    return None if stored is None else decrypt_field(stored, _aad(c.organization_id, c.id, purpose))


def account_of(c: MeetingConnection) -> str | None:
    return _conn_dec(c, "account", c.account_enc)


# ---------------------------------------------------------------- organization configuration

def connector_row(db: Session, org_id: str, provider: str, create: bool = False) -> MeetingConnector | None:
    row = db.scalar(select(MeetingConnector).where(MeetingConnector.organization_id == org_id,
                                                   MeetingConnector.provider == provider))
    if row is None and create:
        row = MeetingConnector(organization_id=org_id, provider=provider, enabled=False)
        db.add(row)
        db.flush()
    return row


def configured(row: MeetingConnector | None) -> bool:
    if row is None or not row.client_id or not row.client_secret_enc:
        return False
    return row.provider != "teams" or bool(row.tenant)


def app_config(row: MeetingConnector) -> AppConfig:
    secret = _secret(row)
    if not configured(row) or secret is None:
        raise _err(409, "connector_not_configured", "La integración no está configurada por la organización.")
    return AppConfig(client_id=row.client_id or "", client_secret=secret, tenant=row.tenant,
                     import_recordings=row.import_recordings)


def _invalidate_connections(db: Session, row: MeetingConnector) -> int:
    n = 0
    for c in db.scalars(select(MeetingConnection).where(MeetingConnection.connector_id == row.id)):
        c.status, c.access_token_enc, c.refresh_token_enc, c.expires_at = "revoked", None, None, None
        n += 1
    return n


def update_config(db: Session, ctx: ActorCtx, provider: str, changes: dict[str, Any]) -> MeetingConnector:
    _adapter(provider)
    row = connector_row(db, ctx.org_id, provider, create=True)
    if row is None:   # create=True always returns a row; explicit for the type checker
        raise not_found("Integración")
    changed: list[str] = []
    app_changed = False
    if "client_id" in changes and changes["client_id"] is not None:
        value = str(changes["client_id"]).strip()
        if value and not CLIENT_ID.match(value):
            raise _err(400, "invalid_client_id", "El identificador de la aplicación no es válido.")
        if value != (row.client_id or ""):
            row.client_id, app_changed = value or None, True
            changed.append("client_id")
    if changes.get("clear_secret"):
        if row.client_secret_enc:
            row.client_secret_enc, app_changed = None, True
            changed.append("client_secret_eliminado")
    elif changes.get("client_secret"):
        value = str(changes["client_secret"])
        if not 8 <= len(value) <= 500 or any(ord(ch) < 32 for ch in value):
            raise _err(400, "invalid_client_secret", "El secreto de la aplicación no es válido.")
        row.client_secret_enc = encrypt_field(value, _aad(ctx.org_id, provider, "client-secret"))
        app_changed = True
        changed.append("client_secret")
    if "tenant" in changes and changes["tenant"] is not None and provider == "teams":
        value = str(changes["tenant"]).strip()
        if value and (not TENANT.match(value) or value.lower() in ("common", "consumers")):
            raise _err(400, "invalid_tenant", "Indique el identificador o dominio del inquilino de su organización "
                                              "(no se admiten “common” ni “consumers”).")
        if value != (row.tenant or ""):
            row.tenant, app_changed = value or None, True
            changed.append("tenant")
    if "import_recordings" in changes and changes["import_recordings"] is not None:
        want = bool(changes["import_recordings"])
        if want and not _adapter(provider).capabilities.recording:
            raise _err(400, "recordings_unsupported", _adapter(provider).capabilities.recording_reason)
        if want != row.import_recordings:
            row.import_recordings = want
            app_changed = app_changed or provider == "teams"   # Teams asks for an extra permission
            changed.append("import_recordings")
    if "enabled" in changes and changes["enabled"] is not None:
        want = bool(changes["enabled"])
        if want and not configured(row):
            raise _err(409, "connector_not_configured", "Complete la configuración antes de activar la integración.")
        if want != row.enabled:
            row.enabled = want
            changed.append("enabled" if want else "disabled")
    if row.enabled and not configured(row):
        row.enabled = False
        changed.append("disabled")
    invalidated = _invalidate_connections(db, row) if app_changed else 0
    if app_changed:
        row.last_check_at, row.last_check_ok, row.last_error_code, row.last_success_at = None, None, None, None
    row.updated_by = ctx.user_id
    db.commit()
    audit.record("integrations.update", "success", ctx.actor(), resource_type="connector", resource_id=provider,
                 details={"changed": changed, "connections_invalidated": invalidated})
    return row


def connection_counts(db: Session, row: MeetingConnector) -> int:
    return len(list(db.scalars(select(MeetingConnection.id).where(MeetingConnection.connector_id == row.id,
                                                                  MeetingConnection.status == "active"))))


# ---------------------------------------------------------------- per-person connection

def connection(db: Session, ctx: ActorCtx, row: MeetingConnector | None) -> MeetingConnection | None:
    if row is None:
        return None
    return db.scalar(select(MeetingConnection).where(MeetingConnection.connector_id == row.id,
                                                     MeetingConnection.user_id == ctx.user_id,
                                                     MeetingConnection.organization_id == ctx.org_id))


def _rate(ctx: ActorCtx) -> None:
    s = get_settings()
    if not limiter.hit(f"connector:{ctx.user_id}", s.connector_user_calls, s.connector_user_window_seconds):
        raise _err(429, "rate_limited", "Demasiadas solicitudes a las plataformas. Espere unos minutos.")


def _usable(db: Session, ctx: ActorCtx, provider: str) -> tuple[Any, MeetingConnector, AppConfig]:
    adapter = _adapter(provider)
    row = connector_row(db, ctx.org_id, provider)
    if row is None or not row.enabled or not configured(row):
        raise _err(409, "connector_disabled", f"La organización no ha activado la integración con {adapter.name}.")
    return adapter, row, app_config(row)


def begin(db: Session, ctx: ActorCtx, session_id: str, provider: str) -> str:
    adapter, _, cfg = _usable(db, ctx, provider)
    _rate(ctx)
    now = utcnow()
    db.execute(delete(ConnectorOAuthState).where(ConnectorOAuthState.expires_at < now))
    state = secrets.token_urlsafe(32)
    verifier, challenge = pkce_pair()
    db.add(ConnectorOAuthState(state_hash=hashlib.sha256(state.encode()).hexdigest(), organization_id=ctx.org_id,
                               user_id=ctx.user_id, session_id=session_id, provider=provider,
                               verifier_enc=encrypt_field(verifier, _aad(ctx.org_id, ctx.user_id, "pkce")),
                               created_at=now, expires_at=now + timedelta(minutes=STATE_MINUTES)))
    url = adapter.authorize_url(cfg, state=state, challenge=challenge, redirect_uri=redirect_uri())
    db.commit()
    audit.record("integrations.authorize_start", "success", ctx.actor(), resource_type="connector",
                 resource_id=provider)
    return url


def _store_tokens(c: MeetingConnection, tokens: TokenSet) -> None:
    c.access_token_enc = _conn_enc(c, "access", tokens.access_token)
    if tokens.refresh_token:
        c.refresh_token_enc = _conn_enc(c, "refresh", tokens.refresh_token)
    c.expires_at = utcnow() + timedelta(seconds=max(60, min(tokens.expires_in or 3600, 86400)))
    if tokens.scope:
        c.scopes = tokens.scope


def complete(db: Session, ctx: ActorCtx, session_id: str, state: str, code: str | None,
             error: str | None) -> MeetingConnection:
    now = utcnow()
    row_state = db.get(ConnectorOAuthState, hashlib.sha256(state.encode()).hexdigest())
    valid = (row_state is not None and row_state.user_id == ctx.user_id and row_state.organization_id == ctx.org_id
             and row_state.session_id == session_id and row_state.used_at is None and row_state.expires_at > now)
    if not valid:
        audit.record("integrations.authorize_complete", "denied", ctx.actor(), resource_type="connector",
                     details={"reason": "invalid_state"})
        raise _err(400, "invalid_state", "La autorización no es válida o venció. Vuelva a iniciar la conexión.")
    if row_state is None:   # unreachable: "valid" implies a row; explicit for the type checker
        raise _err(400, "invalid_state", "La autorización no es válida o venció.")
    row_state.used_at = now
    provider = row_state.provider
    verifier = decrypt_field(row_state.verifier_enc, _aad(ctx.org_id, ctx.user_id, "pkce"))
    db.commit()
    if error or not code:
        audit.record("integrations.authorize_complete", "denied", ctx.actor(), resource_type="connector",
                     resource_id=provider, details={"reason": "declined" if error else "no_code"})
        raise _err(400, "oauth_declined", "La autorización no se completó en la plataforma.")
    adapter, row, cfg = _usable(db, ctx, provider)
    try:
        tokens = adapter.exchange_code(cfg, code=code, verifier=verifier, redirect_uri=redirect_uri())
        label = adapter.account(tokens.access_token)
    except ConnectorError as exc:
        audit.record("integrations.authorize_complete", "failure", ctx.actor(), resource_type="connector",
                     resource_id=provider, details={"code": exc.code, "platform_code": exc.platform_code})
        raise
    c = connection(db, ctx, row)
    if c is None:
        c = MeetingConnection(organization_id=ctx.org_id, connector_id=row.id, user_id=ctx.user_id, provider=provider,
                              status="active")
        db.add(c)
        db.flush()
    c.status, c.last_error_code, c.refresh_token_enc = "active", None, None
    c.account_enc = _conn_enc(c, "account", label)
    _store_tokens(c, tokens)
    db.commit()
    audit.record("integrations.connect", "success", ctx.actor(), resource_type="connector", resource_id=provider,
                 details={"refresh_token": bool(tokens.refresh_token)})
    return c


def disconnect(db: Session, ctx: ActorCtx, provider: str) -> bool:
    adapter = _adapter(provider)
    row = connector_row(db, ctx.org_id, provider)
    c = connection(db, ctx, row)
    if c is None:
        raise not_found("Conexión")
    revoked = False
    token = _conn_dec(c, "refresh", c.refresh_token_enc) or _conn_dec(c, "access", c.access_token_enc)
    if token and row is not None and configured(row):
        try:
            revoked = adapter.revoke(app_config(row), token)
        except ConnectorError:
            revoked = False
    db.delete(c)
    db.commit()
    audit.record("integrations.disconnect", "success", ctx.actor(), resource_type="connector", resource_id=provider,
                 details={"revoked_at_platform": revoked})
    return revoked


def _access_token(db: Session, ctx: ActorCtx, provider: str) -> tuple[Any, MeetingConnector, AppConfig,
                                                                        MeetingConnection, str]:
    adapter, row, cfg = _usable(db, ctx, provider)
    c = connection(db, ctx, row)
    if c is None or c.status != "active" or not c.access_token_enc:
        raise _err(409, "not_connected", f"Conecte su cuenta de {adapter.name} para continuar.")
    if c.expires_at is None or c.expires_at <= utcnow() + timedelta(seconds=60):
        refresh = _conn_dec(c, "refresh", c.refresh_token_enc)
        if not refresh:
            c.status = "expired"
            db.commit()
            raise ConnectorError(409, "reconnect_required", "La autorización venció. Vuelva a conectar su cuenta.")
        try:
            _store_tokens(c, adapter.refresh(cfg, refresh))
        except ConnectorError as exc:
            if exc.code == "reconnect_required":
                c.status, c.access_token_enc, c.refresh_token_enc = "expired", None, None
            c.last_error_code = exc.code
            db.commit()
            raise
        db.commit()
    return adapter, row, cfg, c, _conn_dec(c, "access", c.access_token_enc) or ""


def _call(db: Session, ctx: ActorCtx, c: MeetingConnection, what: str, fn):
    _rate(ctx)
    try:
        result = fn()
    except ConnectorError as exc:
        c.last_error_code = exc.code
        if exc.code == "reconnect_required":
            c.status, c.access_token_enc, c.refresh_token_enc = "expired", None, None
        db.commit()
        audit.record("integrations.call", "failure", ctx.actor(), resource_type="connector", resource_id=c.provider,
                     details={"what": what, "code": exc.code, "platform_code": exc.platform_code})
        raise
    c.last_used_at, c.last_error_code = utcnow(), None
    db.commit()
    return result


def _visible_artifacts(adapter, row: MeetingConnector, arts: list[RemoteArtifact]) -> list[RemoteArtifact]:
    allow_rec = row.import_recordings and adapter.capabilities.recording
    return [a for a in arts if a.kind == "transcripcion" or allow_rec]


def remote_meetings(db: Session, ctx: ActorCtx, provider: str, days: int) -> list[RemoteMeeting]:
    adapter, row, _, c, token = _access_token(db, ctx, provider)
    end = utcnow()
    start = end - timedelta(days=max(1, min(days, 90)))
    items = _call(db, ctx, c, "list_meetings", lambda: adapter.list_meetings(token, start, end))
    for m in items:
        if m.artifacts is not None:
            m.artifacts = _visible_artifacts(adapter, row, m.artifacts)
    items.sort(key=lambda m: m.start or end, reverse=True)
    return items


def remote_artifacts(db: Session, ctx: ActorCtx, provider: str, ref: str) -> list[RemoteArtifact]:
    adapter, row, _, c, token = _access_token(db, ctx, provider)
    recordings = row.import_recordings and adapter.capabilities.recording
    arts = _call(db, ctx, c, "list_artifacts", lambda: adapter.list_artifacts(token, ref, recordings))
    return _visible_artifacts(adapter, row, arts)


def _artifact_hash(provider: str, ref: str, artifact_id: str) -> str:
    return hashlib.sha256(f"{provider}\x00{ref}\x00{artifact_id}".encode()).hexdigest()


def import_artifact(db: Session, ctx: ActorCtx, provider: str, *, ref: str, artifact_id: str, kind: str,
                    title: str, scheduled_at, classification: str, language: str, scopes: list[str], method: str,
                    note: str | None) -> tuple[Meeting, MeetingJob | None]:
    adapter, row, cfg, c, token = _access_token(db, ctx, provider)
    if kind == "grabacion" and not (row.import_recordings and adapter.capabilities.recording):
        raise _err(409, "recordings_disabled", adapter.capabilities.recording_reason
                   or "La organización no permite importar grabaciones de esta plataforma.")
    needed = {"transcripcion"} | ({"grabacion"} if kind == "grabacion" else set())
    if not needed <= set(scopes):
        meetings_labels = {"grabacion": "grabación", "transcripcion": "transcripción"}
        raise _err(409, "consent_required", "Falta declarar el consentimiento para: "
                   + ", ".join(meetings_labels[s] for s in sorted(needed - set(scopes))) + ".",
                   {"missing": sorted(needed - set(scopes))})
    digest = _artifact_hash(provider, ref, artifact_id)
    previous = db.scalar(select(MeetingImport).where(MeetingImport.user_id == ctx.user_id,
                                                     MeetingImport.provider == provider,
                                                     MeetingImport.artifact_hash == digest))
    if previous is not None and previous.meeting_id is not None:
        raise _err(409, "already_imported", "Ya importó este archivo.", {"meeting_id": previous.meeting_id})
    s = get_settings()
    limit = s.max_media_bytes if kind == "grabacion" else s.max_transcript_bytes
    fetched = _call(db, ctx, c, "fetch", lambda: adapter.fetch(cfg, token, ref, artifact_id, kind, limit))
    if kind == "transcripcion":
        transcripts.parse(fetched.filename, fetched.data)   # reject before creating anything
    m = meetings.create(db, ctx, title=title, modality="virtual", platform=provider, series=None,
                        classification=classification, language=language, scheduled_at=scheduled_at)
    job = None
    try:
        meetings.declare_consent(db, ctx, m.id, scopes=scopes, method=method, note=note)
        if kind == "transcripcion":
            meetings.import_transcript(db, ctx, m.id, fetched.filename, fetched.data)
        else:
            _, job = meetings.upload_media(db, ctx, m.id, fetched.filename, fetched.data)
    except AppError:
        meetings.remove(db, ctx, m.id)
        raise
    if previous is None:
        db.add(MeetingImport(organization_id=ctx.org_id, user_id=ctx.user_id, provider=provider,
                             artifact_hash=digest, kind=kind, meeting_id=m.id, created_at=utcnow()))
    else:
        previous.meeting_id, previous.created_at = m.id, utcnow()
    row.last_success_at = utcnow()
    db.commit()
    audit.record("integrations.import", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"provider": provider, "kind": kind, "size": len(fetched.data)})
    return m, job


def check(db: Session, ctx: ActorCtx, provider: str) -> dict[str, Any]:
    """Administrator's real test: their own connection reads the account and the last 7 days."""
    adapter, row, _, c, token = _access_token(db, ctx, provider)
    end = utcnow()
    try:
        label = _call(db, ctx, c, "check_account", lambda: adapter.account(token))
        found = _call(db, ctx, c, "check_list", lambda: adapter.list_meetings(token, end - timedelta(days=7), end))
    except ConnectorError as exc:
        row.last_check_at, row.last_check_ok, row.last_error_code = utcnow(), False, exc.code
        db.commit()
        raise
    row.last_check_at, row.last_check_ok, row.last_error_code = utcnow(), True, None
    db.commit()
    audit.record("integrations.check", "success", ctx.actor(), resource_type="connector", resource_id=provider,
                 details={"meetings": len(found)})
    return {"account": label, "meetings": len(found)}
