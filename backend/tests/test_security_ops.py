"""Phase 8: incident management, containment, detection rules, security center and privacy rights."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, text

from app.core.security import utcnow
from app.models import AuditLog, PrivacyRequest, SecurityEvent, SecurityIncident, UserSession
from app.services import audit, security
from app.services.audit import Actor
from tests.conftest import login, make_user, new_client


def _officer(app, db, org):
    make_user(db, org, "seg@a.co", ["security_officer"], full_name="Sofia Seguridad")
    return _as(app, "seg@a.co")


def _as(app, email):
    c = new_client(app)
    assert login(c, email).status_code == 200, email
    return c


NEW = {"title": "Credenciales filtradas de Mario", "description": "Se vio su contraseña en un chat externo.",
       "category": "credenciales_comprometidas", "severity": "high", "personal_data": True}


def test_incident_lifecycle_containment_and_closing_rules(app, db, two_orgs):
    admin = _officer(app, db, two_orgs["a"])
    member = _as(app, "member@a.co")                 # the person whose access is contained
    r = admin.post("/api/admin/security/incidents", json=NEW)
    assert r.status_code == 201, r.text
    inc = r.json()
    assert inc["number"] == 1 and inc["status"] == "detectado"
    assert set(inc["missing_to_close"]) >= {"causa raíz", "contención"}
    iid = inc["id"]

    # Free text is encrypted at rest.
    db.rollback()
    row = db.get(SecurityIncident, iid)
    assert "Mario" not in row.title_enc and "contraseña" not in (row.description_enc or "")

    # Cannot skip back, cannot close with the analysis missing.
    assert admin.post(f"/api/admin/security/incidents/{iid}/status", json={"status": "clasificado"}).status_code == 200
    assert admin.post(f"/api/admin/security/incidents/{iid}/status", json={"status": "detectado"}).json()["error"]["code"] == "invalid_transition"
    r = admin.post(f"/api/admin/security/incidents/{iid}/status", json={"status": "cerrado"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "incident_incomplete"

    # Containment: the member's sessions are closed for real.
    mid = two_orgs["a_member"].id
    r = admin.post(f"/api/admin/security/incidents/{iid}/containment",
                   json={"action": "revoke_sessions", "membership_id": mid, "note": "Cierre preventivo"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "contenido" and r.json()["contained_at"]
    assert member.get("/api/me").status_code == 401
    db.rollback()
    assert db.scalar(select(UserSession).where(UserSession.user_id == two_orgs["a_member"].user_id,
                                               UserSession.revoked_at.is_(None))) is None

    # Containment cannot target another organization's member (404, not a hint).
    r = admin.post(f"/api/admin/security/incidents/{iid}/containment",
                   json={"action": "suspend_member", "membership_id": two_orgs["b_owner"].id})
    assert r.status_code == 404
    # ...nor someone with more privileges than the officer (anti-escalation is reused).
    r = admin.post(f"/api/admin/security/incidents/{iid}/containment",
                   json={"action": "suspend_member", "membership_id": two_orgs["a_owner"].id})
    assert r.status_code == 403

    # Document and close.
    r = admin.patch(f"/api/admin/security/incidents/{iid}", json={
        "root_cause": "Reutilización de contraseña.", "corrective": "MFA obligatorio para el área.",
        "verification": "Se revisó el acceso 7 días después: sin actividad anómala.",
        "notification_required": True, "notification_note": "Titular informado por escrito."})
    assert r.status_code == 200
    assert admin.post(f"/api/admin/security/incidents/{iid}/status", json={"status": "cerrado"}).json()["error"]["code"] == "incident_incomplete"
    assert admin.patch(f"/api/admin/security/incidents/{iid}", json={"notified": True}).status_code == 200
    for st in ("en_investigacion", "recuperado", "cerrado"):
        r = admin.post(f"/api/admin/security/incidents/{iid}/status", json={"status": st})
        assert r.status_code == 200, r.text
    full = r.json()
    assert full["closed_at"] and full["missing_to_close"] == []
    kinds = [e["kind"] for e in full["entries"]]
    assert {"estado", "contencion", "causa_raiz", "correctiva", "verificacion", "notificacion"} <= set(kinds)
    assert admin.patch(f"/api/admin/security/incidents/{iid}", json={"severity": "low"}).status_code == 409

    # The timeline is append-only and incidents cannot be deleted through the API.
    with pytest.raises(Exception):  # noqa: B017
        db.execute(text("UPDATE incident_entries SET kind='nota'"))
        db.commit()
    db.rollback()
    with pytest.raises(Exception):  # noqa: B017
        db.execute(text("DELETE FROM incident_entries"))
        db.commit()
    db.rollback()
    assert admin.delete(f"/api/admin/security/incidents/{iid}").status_code == 405
    assert db.scalar(select(AuditLog).where(AuditLog.action == "incidents.contain")) is not None


def test_incident_permissions_and_isolation(app, db, two_orgs):
    admin = _officer(app, db, two_orgs["a"])
    assert _as(app, "admin@a.co").post("/api/admin/security/incidents", json=NEW).status_code == 403
    iid = admin.post("/api/admin/security/incidents", json=NEW).json()["id"]
    member = _as(app, "member@a.co")
    assert member.get("/api/admin/security/incidents").status_code == 403
    assert member.post("/api/admin/security/incidents", json=NEW).status_code == 403
    assert member.get("/api/admin/security/overview").status_code == 403
    other = _as(app, "owner@b.co")
    assert other.get(f"/api/admin/security/incidents/{iid}").status_code == 404
    assert other.post(f"/api/admin/security/incidents/{iid}/notes", json={"text": "x"}).status_code == 404
    assert other.get("/api/admin/security/incidents").json() == []
    # Related events must belong to the same organization.
    audit.security_event("account_locked", "medium", org_id=two_orgs["b"].id)
    ev = db.scalar(select(SecurityEvent.id).where(SecurityEvent.organization_id == two_orgs["b"].id))
    r = admin.post("/api/admin/security/incidents", json={**NEW, "related_events": [ev]})
    assert r.status_code == 404


def test_detection_rules_raise_deduplicated_events(app, db, two_orgs):
    a = two_orgs["a"]
    uid = two_orgs["a_member"].user_id
    for _ in range(45):
        audit.record("documents.download", "success", Actor(user_id=uid, org_id=a.id))
    for _ in range(16):
        audit.record("authz.check", "denied", Actor(user_id=uid, org_id=a.id))
    for _ in range(3):
        audit.record("documents.download", "success", Actor(user_id=two_orgs["a_admin"].user_id, org_id=a.id))
    n = security.run_detection(db)
    assert n == 2
    types = set(db.scalars(select(SecurityEvent.event_type).where(SecurityEvent.organization_id == a.id)))
    assert {"detection.mass_downloads", "detection.access_denied"} <= types
    assert security.run_detection(db) == 0                      # same window: not raised twice
    # Nothing leaks to the other organization.
    assert db.scalar(select(SecurityEvent).where(SecurityEvent.organization_id == two_orgs["b"].id)) is None


def test_detection_new_location_and_session_manipulation(db, two_orgs, monkeypatch):
    import time
    a = two_orgs["a"]
    uid = two_orgs["a_admin"].user_id
    audit.record("auth.login", "success", Actor(user_id=uid, org_id=a.id, ip="10.0.0.1"))   # history
    time.sleep(1.5)
    monkeypatch.setattr(security, "WINDOW", timedelta(seconds=1))                             # short window
    audit.record("auth.login", "success", Actor(user_id=uid, org_id=a.id, ip="203.0.113.9"))
    audit.security_event("refresh_token_reuse", "high", org_id=a.id, user_id=uid)
    security.run_detection(db)
    types = set(db.scalars(select(SecurityEvent.event_type).where(SecurityEvent.organization_id == a.id)))
    assert {"detection.new_location", "detection.session_manipulation"} <= types

def test_resource_probing_raises_one_event(app, db, two_orgs):
    c = _as(app, "member@a.co")
    for i in range(35):
        assert c.get(f"/api/documents/00000000-0000-0000-0000-{i:012d}").status_code == 404
    evs = list(db.scalars(select(SecurityEvent).where(SecurityEvent.event_type == "resource_probing")))
    assert len(evs) == 1 and evs[0].organization_id == two_orgs["a"].id
    assert evs[0].user_id == two_orgs["a_member"].user_id


def test_security_overview_and_chain_status(app, db, two_orgs):
    admin = _as(app, "admin@a.co")
    r = admin.get("/api/admin/security/overview")
    assert r.status_code == 200
    o = r.json()
    assert o["members_active"] == 3 and o["sessions_active"] >= 1 and o["audit_chain"]["ok"] is True
    assert set(o["backups"]) >= {"configured", "last_verified_at", "verified_available"}
    assert "path" not in str(o["backups"]).lower()
    # Managing requires security:manage (admins only read); verification is audited.
    assert admin.post("/api/admin/security/audit-chain/verify").status_code == 403
    r = _officer(app, db, two_orgs["a"]).post("/api/admin/security/audit-chain/verify")
    assert r.status_code == 200 and r.json()["ok"] is True
    sessions = admin.get("/api/admin/security/sessions").json()
    assert all(s["email"].endswith("@a.co") for s in sessions)


def test_privacy_export_requests_and_queue(app, db, two_orgs):
    member = _as(app, "member@a.co")
    r = member.get("/api/me/data-export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["profile"]["email"] == "member@a.co"
    assert "password_hash" not in r.text and "mfa_secret" not in r.text and "token" not in r.text.lower()
    assert any(a["action"] == "auth.login" for a in data["activity"])

    r = member.post("/api/me/privacy-requests", json={"kind": "eliminacion", "detail": "Borren mis conversaciones."})
    assert r.status_code == 201
    req = r.json()
    assert req["status"] == "recibida" and req["due_at"] > req["created_at"]
    db.rollback()
    row = db.get(PrivacyRequest, req["id"])
    assert "conversaciones" not in row.detail_enc

    assert member.get("/api/admin/privacy-requests").status_code == 403
    admin = _as(app, "admin@a.co")
    queue = admin.get("/api/admin/privacy-requests").json()
    assert [q["requester_email"] for q in queue] == ["member@a.co"]
    assert _as(app, "owner@b.co").get("/api/admin/privacy-requests").json() == []
    assert _as(app, "owner@b.co").patch(f"/api/admin/privacy-requests/{req['id']}",
                                        json={"status": "resuelta", "response": "x"}).status_code == 404
    r = admin.patch(f"/api/admin/privacy-requests/{req['id']}", json={"status": "resuelta"})
    assert r.status_code == 422                                  # an answer to the person is required
    r = admin.patch(f"/api/admin/privacy-requests/{req['id']}",
                    json={"status": "resuelta", "response": "Se eliminaron sus 2 conversaciones."})
    assert r.status_code == 200 and r.json()["resolved_at"]
    mine = member.get("/api/me/privacy-requests").json()
    assert mine[0]["response"].startswith("Se eliminaron")
    assert admin.patch(f"/api/admin/privacy-requests/{req['id']}",
                       json={"status": "rechazada", "response": "x"}).status_code == 409


def test_business_day_due_dates():
    from datetime import datetime

    from app.services.privacy import add_business_days
    friday = datetime(2026, 12, 18, 10, 0)
    assert add_business_days(friday, 1).weekday() == 0              # Monday
    assert (add_business_days(friday, 10) - friday).days == 14
