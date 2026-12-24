"""Self-service registration creates a new isolated organization with its owner."""

from sqlalchemy import select

from app.models import AuditLog
from tests.conftest import make_org, make_user


def _payload(**overrides):
    data = {
        "org_name": "Nueva Empresa",
        "org_slug": "nueva-empresa",
        "full_name": "Laura Dueña",
        "email": "laura@nueva.co",
        "password": "Clave-Fuerte-2026!",
    }
    data.update(overrides)
    return data


def test_register_creates_org_owner_and_session(client, db):
    r = client.post("/api/auth/register", json=_payload())
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert "httponly" in next(c for c in r.headers.get_list("set-cookie") if c.startswith("corpus_access=")).lower()
    me = client.get("/api/me").json()
    assert me["email"] == "laura@nueva.co"
    assert me["organization"]["name"] == "Nueva Empresa"
    assert me["organization"]["slug"] == "nueva-empresa"
    assert "owner" in me["roles"] and "users:manage" in me["permissions"]
    assert me["must_change_password"] is False
    actions = db.scalars(select(AuditLog.action)).all()
    assert "org.bootstrap" in actions and "auth.register" in actions


def test_register_enforces_password_policy(client):
    r = client.post("/api/auth/register", json=_payload(password="corta"))
    assert r.status_code == 400 and r.json()["error"]["code"] == "weak_password"
    r = client.post("/api/auth/register", json=_payload(password="Laura-Clave-2026!"))
    assert r.status_code == 400 and r.json()["error"]["code"] == "weak_password"


def test_register_rejects_existing_email(client, db):
    org = make_org(db, "acme")
    make_user(db, org, "laura@nueva.co", ["member"])
    r = client.post("/api/auth/register", json=_payload())
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_exists"


def test_register_rejects_duplicate_or_invalid_slug(client, db):
    make_org(db, "nueva-empresa")
    r = client.post("/api/auth/register", json=_payload())
    assert r.status_code == 409 and r.json()["error"]["code"] == "org_exists"
    r = client.post("/api/auth/register", json=_payload(org_slug="Mayusculas", email="otra@nueva.co"))
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_slug"


def test_register_rate_limit_per_ip(client):
    for i in range(5):
        r = client.post("/api/auth/register", json=_payload(email=f"u{i}@nueva.co", org_slug=f"org-nueva-{i}"))
        assert r.status_code == 200
    r = client.post("/api/auth/register", json=_payload(email="u6@nueva.co", org_slug="org-nueva-6"))
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
