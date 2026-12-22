"""Multi-tenant isolation and access-control tests (horizontal, vertical, cross-organization,
identifier manipulation, mass assignment and privilege escalation)."""

from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import select

from app.core.config import get_settings
from app.models import AuditLog, Membership, UserSession
from tests.conftest import login, make_user, new_client


def _as(app, email):
    c = new_client(app)
    assert login(c, email).status_code == 200
    return c


def test_admin_only_sees_own_organization(app, two_orgs):
    c = _as(app, "admin@a.co")
    emails = {u["email"] for u in c.get("/api/admin/users").json()}
    assert emails == {"owner@a.co", "admin@a.co", "member@a.co"}


def test_cross_org_identifiers_return_404(app, two_orgs):
    c = _as(app, "owner@a.co")
    b_id = two_orgs["b_owner"].id
    assert c.get(f"/api/admin/users/{b_id}").status_code == 404
    assert c.patch(f"/api/admin/users/{b_id}", json={"status": "suspended"}).status_code == 404
    assert c.post(f"/api/admin/users/{b_id}/reset-password").status_code == 404
    assert c.post(f"/api/admin/users/{b_id}/revoke-sessions").status_code == 404
    # And B's owner is untouched
    assert _as(app, "owner@b.co").get("/api/me").status_code == 200


def test_organization_id_in_payload_is_rejected(app, two_orgs):
    c = _as(app, "owner@a.co")
    r = c.post("/api/admin/users", json={"email": "x@x.co", "full_name": "Equis Persona",
                                         "organization_id": two_orgs["b"].id})
    assert r.status_code == 422


def test_new_user_lands_in_callers_org_only(app, db, two_orgs):
    c = _as(app, "admin@a.co")
    r = c.post("/api/admin/users", json={"email": "nuevo@a.co", "full_name": "Nuevo Usuario"})
    assert r.status_code == 201
    assert r.json()["temporary_password"]
    m = db.scalar(select(Membership).where(Membership.id == r.json()["member"]["id"]))
    assert m.organization_id == two_orgs["a"].id


def test_member_cannot_use_admin_endpoints(app, two_orgs):
    c = _as(app, "member@a.co")
    for method, path in [("get", "/api/admin/users"), ("get", "/api/admin/audit"),
                         ("get", "/api/admin/security-events"), ("get", "/api/admin/roles")]:
        assert getattr(c, method)(path).status_code == 403, path
    r = c.post("/api/admin/users", json={"email": "y@a.co", "full_name": "Ye Persona"})
    assert r.status_code == 403


def test_admin_cannot_escalate(app, two_orgs):
    c = _as(app, "admin@a.co")
    member_id = two_orgs["a_member"].id
    # owner can only be granted by an owner
    assert c.patch(f"/api/admin/users/{member_id}", json={"role_keys": ["owner"]}).status_code == 403
    # security_officer has security:manage, which admin lacks
    assert c.patch(f"/api/admin/users/{member_id}", json={"role_keys": ["security_officer"]}).status_code == 403
    # cannot change own roles
    own = two_orgs["a_admin"].id
    assert c.patch(f"/api/admin/users/{own}", json={"role_keys": ["owner"]}).status_code == 403
    # cannot reset the owner's password
    owner = two_orgs["a_owner"].id
    assert c.post(f"/api/admin/users/{owner}/reset-password").status_code == 403


def test_admin_cannot_act_on_more_privileged_members(app, db, two_orgs):
    """Found in E2E: with two owners, an admin could suspend one. Target must not exceed the actor."""
    a = two_orgs["a"]
    make_user(db, a, "owner2@a.co", ["owner"], full_name="Segundo Owner")
    officer = make_user(db, a, "officer@a.co", ["security_officer"], full_name="Sofia Oficial")
    c = _as(app, "admin@a.co")
    owner = two_orgs["a_owner"].id
    assert c.patch(f"/api/admin/users/{owner}", json={"status": "suspended"}).status_code == 403
    assert c.patch(f"/api/admin/users/{owner}", json={"department_id": None}).status_code == 403
    # security_officer holds security:manage, which admin lacks
    assert c.patch(f"/api/admin/users/{officer.id}", json={"role_keys": ["member"]}).status_code == 403
    assert c.patch(f"/api/admin/users/{officer.id}", json={"status": "suspended"}).status_code == 403
    denied = db.scalars(select(AuditLog).where(AuditLog.action == "users.manage_denied")).all()
    assert len(denied) == 4
    # still allowed on an equal-or-lower member
    assert c.patch(f"/api/admin/users/{two_orgs['a_member'].id}", json={"status": "suspended"}).status_code == 200


def test_last_owner_is_protected(app, db, two_orgs):
    a = two_orgs["a"]
    second = make_user(db, a, "owner2@a.co", ["owner"], full_name="Segundo Owner")
    c = _as(app, "owner2@a.co")
    first = two_orgs["a_owner"].id
    assert c.patch(f"/api/admin/users/{first}", json={"role_keys": ["admin"]}).status_code == 200
    c1 = _as(app, "owner@a.co")  # now admin
    assert c1.patch(f"/api/admin/users/{second.id}", json={"role_keys": ["member"]}).status_code == 403


def test_suspending_member_revokes_their_sessions(app, two_orgs):
    victim = _as(app, "member@a.co")
    admin = _as(app, "admin@a.co")
    mid = two_orgs["a_member"].id
    assert admin.patch(f"/api/admin/users/{mid}", json={"status": "suspended"}).status_code == 200
    assert victim.get("/api/me").status_code == 401


def test_token_org_claim_must_match_session(app, db, two_orgs):
    """Even with a validly signed token, a session of org A cannot be used for org B."""
    c = _as(app, "owner@a.co")
    sid = db.scalar(select(UserSession.id).where(UserSession.user_id == two_orgs["a_owner"].user_id))
    s = get_settings()
    now = datetime.now(UTC)
    token = jwt.encode({"sub": two_orgs["a_owner"].user_id, "sid": sid, "org": two_orgs["b"].id,
                        "pur": "access", "iss": s.jwt_issuer, "aud": s.jwt_audience, "iat": now,
                        "exp": now + timedelta(minutes=5), "jti": "t"},
                       s.jwt_secret.get_secret_value(), algorithm="HS256")
    c.cookies.set("corpus_access", token)
    assert c.get("/api/me").status_code == 401


def test_audit_log_is_scoped_to_organization(app, db, two_orgs):
    _as(app, "owner@b.co").get("/api/me")
    c = _as(app, "owner@a.co")
    items = c.get("/api/admin/audit?limit=200").json()["items"]
    assert items
    assert all(i["actor_user_id"] != two_orgs["b_owner"].user_id for i in items)
    b_rows = db.scalars(select(AuditLog).where(AuditLog.organization_id == two_orgs["b"].id)).all()
    assert b_rows and {i["id"] for i in items}.isdisjoint({r.id for r in b_rows})
