"""Security operations (phase 8): incident management, containment, detection rules and the
security-center overview. Everything is scoped to the caller's organization.

Incidents follow the procedure of docs/INCIDENTES.md: detección → clasificación → contención →
investigación → recuperación → (notificación) → documentación → causa raíz → medidas correctivas →
verificación posterior. Incidents cannot be deleted and their timeline is append-only (triggers): an
incident is never hidden, it is closed with its analysis documented.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_field, encrypt_field
from app.core.errors import AppError, not_found
from app.core.security import utcnow
from app.models import (AuditLog, IncidentEntry, MeetingConnection, Membership, SecurityEvent, SecurityIncident, User,
                        UserSession)
from app.repositories import identity as repo
from app.services import audit
from app.services.organizations import ActorCtx, update_member

log = logging.getLogger("corpus.security")

FLOW = ("detectado", "clasificado", "contenido", "en_investigacion", "recuperado", "cerrado")
CONTAINMENT = ("revoke_sessions", "suspend_member", "revoke_integrations")
MAX_TEXT = 8000


# ------------------------------------------------------------------------------------------ helpers

def _aad(org_id: str, inc_id: str, purpose: str) -> str:
    return f"incident:{org_id}:{inc_id}:{purpose}"


def enc(inc: SecurityIncident, purpose: str, value: str | None) -> str | None:
    return None if value is None else encrypt_field(value, _aad(inc.organization_id, inc.id, purpose))


def dec(inc: SecurityIncident, purpose: str, stored: str | None) -> str | None:
    return None if stored is None else decrypt_field(stored, _aad(inc.organization_id, inc.id, purpose))


def entry_text(e: IncidentEntry) -> str | None:
    return None if e.text_enc is None else decrypt_field(e.text_enc, _aad(e.organization_id, e.incident_id, f"entry:{e.kind}"))


def get_incident(db: Session, ctx: ActorCtx, incident_id: str) -> SecurityIncident:
    inc = db.get(SecurityIncident, incident_id)
    if inc is None or inc.organization_id != ctx.org_id:
        raise not_found("Incidente")
    return inc


def _entry(db: Session, inc: SecurityIncident, ctx: ActorCtx | None, kind: str, text: str | None = None,
           details: dict | None = None) -> None:
    db.add(IncidentEntry(organization_id=inc.organization_id, incident_id=inc.id, kind=kind,
                         author_id=ctx.user_id if ctx else None, details=details,
                         text_enc=None if text is None else encrypt_field(
                             text, _aad(inc.organization_id, inc.id, f"entry:{kind}"))))


def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    text = text.strip()
    if len(text) > MAX_TEXT:
        raise AppError(422, "text_too_long", f"El texto supera {MAX_TEXT} caracteres.")
    return text or None


# ---------------------------------------------------------------------------------------- incidents

def list_incidents(db: Session, ctx: ActorCtx, status: str | None = None) -> list[SecurityIncident]:
    q = select(SecurityIncident).where(SecurityIncident.organization_id == ctx.org_id)
    if status == "abiertos":
        q = q.where(SecurityIncident.status != "cerrado")
    elif status:
        q = q.where(SecurityIncident.status == status)
    return list(db.scalars(q.order_by(SecurityIncident.number.desc()).limit(200)))


def _valid_events(db: Session, org_id: str, ids: list[int]) -> list[int]:
    if not ids:
        return []
    found = set(db.scalars(select(SecurityEvent.id).where(SecurityEvent.organization_id == org_id,
                                                         SecurityEvent.id.in_(ids[:50]))))
    if len(found) != len(set(ids[:50])):
        raise not_found("Evento de seguridad")
    return sorted(found)


def create_incident(db: Session, ctx: ActorCtx, *, title: str, description: str | None, category: str,
                    severity: str, personal_data: bool, related_events: list[int],
                    detected_at: datetime | None = None) -> SecurityIncident:
    title = _clean(title)
    if not title:
        raise AppError(422, "title_required", "El título es obligatorio.")
    events = _valid_events(db, ctx.org_id, related_events)
    for _ in range(3):
        number = (db.scalar(select(func.max(SecurityIncident.number))
                            .where(SecurityIncident.organization_id == ctx.org_id)) or 0) + 1
        inc = SecurityIncident(organization_id=ctx.org_id, number=number, title_enc="", category=category,
                               severity=severity, status="detectado", created_by=ctx.user_id, owner_id=ctx.user_id,
                               detected_at=min(detected_at or utcnow(), utcnow()), personal_data=personal_data,
                               related_events=events)
        db.add(inc)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            continue
        inc.title_enc = enc(inc, "title", title[:300])
        inc.description_enc = enc(inc, "description", _clean(description))
        _entry(db, inc, ctx, "estado", details={"to": "detectado"})
        db.commit()
        break
    else:
        raise AppError(409, "conflict", "No se pudo numerar el incidente; intente de nuevo.")
    audit.record("incidents.create", "success", ctx.actor(), resource_type="incident", resource_id=inc.id,
                 details={"number": inc.number, "category": category, "severity": severity,
                          "personal_data": personal_data, "related_events": len(events)})
    if severity in ("high", "critical"):
        audit.security_event("incident_opened", severity, org_id=ctx.org_id, user_id=ctx.user_id, ip=ctx.ip,
                             details={"incident": inc.number})
    return inc


def _closing_problems(inc: SecurityIncident) -> list[str]:
    missing = []
    if not inc.root_cause_enc:
        missing.append("causa raíz")
    if not inc.corrective_enc:
        missing.append("medidas correctivas")
    if not inc.verification_enc:
        missing.append("verificación posterior")
    if inc.notification_required is None:
        missing.append("decisión sobre notificación")
    elif inc.notification_required and inc.notified_at is None:
        missing.append("registro de la notificación")
    if inc.contained_at is None:
        missing.append("contención")
    return missing


def change_status(db: Session, ctx: ActorCtx, incident_id: str, to: str, note: str | None) -> SecurityIncident:
    inc = get_incident(db, ctx, incident_id)
    if inc.status == "cerrado":
        raise AppError(409, "incident_closed", "El incidente está cerrado; abra uno nuevo si reaparece.")
    if to not in FLOW or FLOW.index(to) <= FLOW.index(inc.status):
        raise AppError(409, "invalid_transition", "El incidente solo avanza en el procedimiento; no retrocede.")
    if to == "cerrado":
        missing = _closing_problems(inc)
        if missing:
            raise AppError(409, "incident_incomplete", "Para cerrar falta documentar: " + ", ".join(missing) + ".",
                           {"missing": missing})
    now = utcnow()
    prev, inc.status = inc.status, to
    if FLOW.index(to) >= FLOW.index("contenido") and inc.contained_at is None:
        inc.contained_at = now
    if FLOW.index(to) >= FLOW.index("recuperado") and inc.recovered_at is None:
        inc.recovered_at = now
    if to == "cerrado":
        inc.closed_at = now
    _entry(db, inc, ctx, "estado", _clean(note), {"from": prev, "to": to})
    db.commit()
    audit.record("incidents.status", "success", ctx.actor(), resource_type="incident", resource_id=inc.id,
                 details={"from": prev, "to": to})
    return inc


ANALYSIS_FIELDS = {"root_cause": ("root_cause_enc", "causa_raiz"), "corrective": ("corrective_enc", "correctiva"),
                   "verification": ("verification_enc", "verificacion")}


def update_incident(db: Session, ctx: ActorCtx, incident_id: str, changes: dict) -> SecurityIncident:
    inc = get_incident(db, ctx, incident_id)
    if inc.status == "cerrado":
        raise AppError(409, "incident_closed", "El incidente está cerrado.")
    done: dict = {}
    for k in ("category", "severity", "personal_data"):
        if k in changes and changes[k] is not None and changes[k] != getattr(inc, k):
            done[k] = {"from": getattr(inc, k), "to": changes[k]}
            setattr(inc, k, changes[k])
    if "owner_membership_id" in changes and changes["owner_membership_id"]:
        m = repo.get_membership(db, ctx.org_id, changes["owner_membership_id"])
        if m is None:
            raise not_found("Responsable")
        inc.owner_id = m.user_id
        done["owner"] = m.user_id
    for k, (col, kind) in ANALYSIS_FIELDS.items():
        if k in changes and changes[k] is not None:
            text = _clean(changes[k])
            setattr(inc, col, enc(inc, k, text))
            if k == "verification":
                inc.verified_at = utcnow() if text else None
            _entry(db, inc, ctx, kind, text)
            done[k] = bool(text)
    if changes.get("notification_required") is not None:
        inc.notification_required = changes["notification_required"]
        done["notification_required"] = inc.notification_required
        _entry(db, inc, ctx, "notificacion", _clean(changes.get("notification_note")),
               {"required": inc.notification_required})
    if changes.get("notified"):
        if not inc.notification_required:
            raise AppError(409, "notification_not_required", "Marque primero que la notificación es necesaria.")
        inc.notified_at = utcnow()
        done["notified"] = True
        _entry(db, inc, ctx, "notificacion", _clean(changes.get("notification_note")), {"notified": True})
    if any(k in done for k in ("category", "severity", "personal_data", "owner")):
        _entry(db, inc, ctx, "nota", None, {"changed": sorted(k for k in done if k in
                                                              ("category", "severity", "personal_data", "owner"))})
    db.commit()
    audit.record("incidents.update", "success", ctx.actor(), resource_type="incident", resource_id=inc.id,
                 details={"fields": sorted(done)})
    return inc


def add_note(db: Session, ctx: ActorCtx, incident_id: str, kind: str, text: str) -> SecurityIncident:
    inc = get_incident(db, ctx, incident_id)
    text = _clean(text)
    if not text:
        raise AppError(422, "text_required", "Escriba la nota.")
    _entry(db, inc, ctx, kind, text)
    inc.updated_at = utcnow()
    db.commit()
    audit.record("incidents.note", "success", ctx.actor(), resource_type="incident", resource_id=inc.id,
                 details={"kind": kind})
    return inc


def entries(db: Session, inc: SecurityIncident) -> list[IncidentEntry]:
    return list(db.scalars(select(IncidentEntry).where(IncidentEntry.incident_id == inc.id,
                                                       IncidentEntry.organization_id == inc.organization_id)
                           .order_by(IncidentEntry.id)))


def contain(db: Session, ctx: ActorCtx, incident_id: str, action: str, membership_id: str,
            note: str | None) -> dict:
    """Containment on one member of the organization: close their sessions, suspend them (which also
    closes their sessions) or revoke their meeting-platform authorizations."""
    inc = get_incident(db, ctx, incident_id)
    if inc.status == "cerrado":
        raise AppError(409, "incident_closed", "El incidente está cerrado.")
    m = repo.get_membership(db, ctx.org_id, membership_id)
    if m is None:
        raise not_found("Usuario")
    if action == "suspend_member":
        update_member(db, ctx, m.id, status="suspended", role_keys=None, department_id=None, set_department=False)
        result = {"suspended": True}
    elif action == "revoke_sessions":
        if m.id == ctx.membership_id:
            raise AppError(409, "own_sessions", "Para cerrar sus propias sesiones use Mi cuenta.")
        n = 0
        for s in db.scalars(select(UserSession).where(UserSession.user_id == m.user_id,
                                                      UserSession.organization_id == ctx.org_id,
                                                      UserSession.revoked_at.is_(None))):
            s.revoked_at, s.revoked_reason = utcnow(), "incident_containment"
            n += 1
        result = {"sessions_revoked": n}
    elif action == "revoke_integrations":
        n = 0
        for c in db.scalars(select(MeetingConnection).where(MeetingConnection.organization_id == ctx.org_id,
                                                            MeetingConnection.user_id == m.user_id,
                                                            MeetingConnection.status != "revoked")):
            c.status, c.access_token_enc, c.refresh_token_enc, c.expires_at = "revoked", None, None, None
            n += 1
        result = {"connections_revoked": n}
    else:
        raise AppError(422, "invalid_action", "Acción de contención no válida.")
    inc = get_incident(db, ctx, incident_id)
    if inc.contained_at is None:
        inc.contained_at = utcnow()
    if FLOW.index(inc.status) < FLOW.index("contenido"):
        _entry(db, inc, ctx, "estado", None, {"from": inc.status, "to": "contenido"})
        inc.status = "contenido"
    _entry(db, inc, ctx, "contencion", _clean(note), {"action": action, "membership_id": m.id, **result})
    db.commit()
    audit.record("incidents.contain", "success", ctx.actor(), resource_type="incident", resource_id=inc.id,
                 details={"action": action, "membership_id": m.id, **result})
    audit.security_event("incident_containment", "medium", org_id=ctx.org_id, user_id=m.user_id, ip=ctx.ip,
                         details={"incident": inc.number, "action": action})
    return result


# ---------------------------------------------------------------------------------------- detection

# rule -> (audit actions, outcomes or None for any, group by, threshold per window, severity, label)
WINDOW = timedelta(hours=1)
RULES: dict[str, tuple[tuple[str, ...], tuple[str, ...] | None, str, int, str]] = {
    "auth_failures": (("auth.login", "auth.mfa"), ("failure", "denied"), "actor", 10, "high"),
    "access_denied": (("authz.check", "users.manage_denied", "documents.update", "documents.delete",
                       "datasets.update", "datasets.delete", "meetings.access", "meetings.delete",
                       "agents.configure"), ("denied",), "actor", 15, "high"),
    "mass_downloads": (("documents.download", "datasets.download"), ("success",), "actor", 40, "high"),
    "mass_queries": (("analytics.query", "ai.message"), ("success",), "actor", 200, "medium"),
    "unusual_exports": (("reports.export", "meetings.report_export"), ("success",), "actor", 25, "medium"),
    "permission_changes": (("users.update", "users.add", "users.password_reset"), ("success",), "org", 10, "medium"),
    "tool_overuse": (("agents.launch", "agents.approval"), None, "actor", 30, "medium"),
    "integration_errors": (("integrations.call", "integrations.authorize_complete"), ("failure", "denied"), "org", 15,
                           "medium"),
}
EVENT_RULES = {"agent_tool_denied": ("tool_denied_burst", 5, "medium"),
               "refresh_token_reuse": ("session_manipulation", 1, "high")}


def _already_flagged(db: Session, org_id: str | None, event_type: str, subject: str, since: datetime) -> bool:
    for d in db.scalars(select(SecurityEvent.details).where(SecurityEvent.event_type == event_type,
                                                           SecurityEvent.organization_id == org_id,
                                                           SecurityEvent.created_at >= since)):
        if isinstance(d, dict) and d.get("subject") == subject:
            return True
    return False


def _orgs_of(db: Session, user_id: str) -> list[str]:
    return list(db.scalars(select(Membership.organization_id).where(Membership.user_id == user_id)))


def run_detection(db: Session, now: datetime | None = None) -> int:
    """Evaluates the rules over the last hour of the audit trail and raises one ``detection.<rule>``
    security event per subject and window (deduplicated over two windows). Returns events raised."""
    now = now or utcnow()
    since = now - WINDOW
    raised = 0

    def flag(rule: str, org_id: str | None, user_id: str | None, subject: str, count: int, severity: str,
             extra: dict | None = None) -> None:
        nonlocal raised
        etype = f"detection.{rule}"
        if _already_flagged(db, org_id, etype, subject, now - 2 * WINDOW):
            return
        audit.security_event(etype, severity, org_id=org_id, user_id=user_id,
                             details={"subject": subject, "count": count, "window_minutes": 60, **(extra or {})})
        raised += 1

    for rule, (actions, outcomes, group, threshold, severity) in RULES.items():
        q = select(AuditLog.organization_id, AuditLog.actor_user_id).where(AuditLog.created_at >= since,
                                                                          AuditLog.created_at <= now,
                                                                          AuditLog.action.in_(actions))
        if outcomes:
            q = q.where(AuditLog.outcome.in_(outcomes))
        counts: Counter = Counter()
        for org_id, user_id in db.execute(q):
            if group == "actor":
                if user_id:
                    counts[(org_id, user_id)] += 1
            elif org_id:
                counts[(org_id, None)] += 1
        for (org_id, user_id), n in counts.items():
            if n < threshold:
                continue
            orgs = [org_id] if org_id else _orgs_of(db, user_id) if user_id else []
            for o in orgs:
                flag(rule, o, user_id, f"{group}:{user_id or o}", n, severity)

    # Event-based rules (bursts of events already recorded by other controls).
    for etype, (rule, threshold, severity) in EVENT_RULES.items():
        counts = Counter(db.execute(select(SecurityEvent.organization_id, SecurityEvent.user_id)
                                    .where(SecurityEvent.event_type == etype, SecurityEvent.created_at >= since,
                                           SecurityEvent.created_at <= now)).all())
        for (org_id, user_id), n in counts.items():
            if n >= threshold:
                for o in ([org_id] if org_id else _orgs_of(db, user_id) if user_id else []):
                    flag(rule, o, user_id, f"actor:{user_id or o}", n, severity)

    # Anomalous access: a successful sign-in from an address never used by that person in 30 days.
    logins = db.execute(select(AuditLog.organization_id, AuditLog.actor_user_id, AuditLog.ip_address)
                        .where(AuditLog.action == "auth.login", AuditLog.outcome == "success",
                               AuditLog.created_at >= since, AuditLog.created_at <= now,
                               AuditLog.ip_address.is_not(None))).all()
    for org_id, user_id, ip in set(logins):
        if not user_id:
            continue
        seen_before = db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "auth.login", AuditLog.outcome == "success", AuditLog.actor_user_id == user_id,
            AuditLog.ip_address == ip, AuditLog.created_at < since, AuditLog.created_at >= now - timedelta(days=30)))
        had_history = db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "auth.login", AuditLog.outcome == "success", AuditLog.actor_user_id == user_id,
            AuditLog.created_at < since))
        if had_history and not seen_before:
            for o in ([org_id] if org_id else _orgs_of(db, user_id)):
                flag("new_location", o, user_id, f"actor:{user_id}:{ip}", 1, "low", {"ip": ip})
    db.rollback()
    if raised:
        log.warning("detection raised %d event(s)", raised)
    return raised


# ----------------------------------------------------------------------------------------- overview

_chain_cache: dict = {"at": None, "ok": None, "broken": None}
CHAIN_TTL = timedelta(minutes=10)


def audit_chain_status(db: Session, refresh: bool = False) -> dict:
    now = utcnow()
    if refresh or _chain_cache["at"] is None or now - _chain_cache["at"] > CHAIN_TTL:
        ok, broken = audit.verify_audit_chain(db)
        _chain_cache.update(at=now, ok=ok, broken=broken)
        if not ok:
            audit.security_event("audit_chain_broken", "critical", details={"first_broken_id": broken})
    return {"checked_at": _chain_cache["at"], "ok": _chain_cache["ok"]}


def overview(db: Session, ctx: ActorCtx) -> dict:
    from app.ops import backup
    now = utcnow()
    members = list(db.scalars(select(Membership).where(Membership.organization_id == ctx.org_id)))
    active = [m for m in members if m.status == "active"]
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_([m.user_id for m in active])))} if active else {}
    sessions = db.scalar(select(func.count()).select_from(UserSession).where(
        UserSession.organization_id == ctx.org_id, UserSession.revoked_at.is_(None),
        UserSession.expires_at > now, UserSession.idle_expires_at > now)) or 0
    week = now - timedelta(days=7)
    by_sev = dict(db.execute(select(SecurityEvent.severity, func.count()).where(
        SecurityEvent.organization_id == ctx.org_id, SecurityEvent.created_at >= week)
        .group_by(SecurityEvent.severity)).all())
    detections = db.scalar(select(func.count()).select_from(SecurityEvent).where(
        SecurityEvent.organization_id == ctx.org_id, SecurityEvent.created_at >= week,
        SecurityEvent.event_type.like("detection.%"))) or 0
    open_inc = list(db.scalars(select(SecurityIncident).where(SecurityIncident.organization_id == ctx.org_id,
                                                              SecurityIncident.status != "cerrado")))
    locked = sum(1 for u in users.values() if u.locked_until and u.locked_until > now)
    from app.models import MeetingPolicy
    policy = db.scalar(select(MeetingPolicy).where(MeetingPolicy.organization_id == ctx.org_id))
    return {
        "members_active": len(active),
        "members_suspended": len(members) - len(active),
        "mfa_enabled": sum(1 for u in users.values() if u.mfa_enabled),
        "accounts_locked": locked,
        "sessions_active": sessions,
        "events_7d": {s: by_sev.get(s, 0) for s in ("low", "medium", "high", "critical")},
        "detections_7d": detections,
        "incidents_open": len(open_inc),
        "incidents_open_critical": sum(1 for i in open_inc if i.severity in ("high", "critical")),
        "audit_chain": audit_chain_status(db),
        "backups": backup.status_summary(db),
        "retention": None if policy is None else {
            k: getattr(policy, k) for k in ("keep_recordings", "recording_days", "transcript_days", "report_days",
                                            "derived_days")},
    }
