import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db.session import get_engine, get_sessionmaker
from app.services.audit import verify_audit_chain
from tests.conftest import login, make_org, make_user


def test_security_headers(client):
    r = client.get("/api/health")
    h = r.headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in h["content-security-policy"]
    assert h["cache-control"] == "no-store"
    assert "server" not in {k.lower() for k in h if h[k].lower().startswith("uvicorn")}


def test_payload_too_large(client):
    r = client.post("/api/auth/login", content=b"x" * 1_100_000, headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_validation_errors_do_not_echo_secrets(client):
    r = client.post("/api/auth/login", json={"email": "no-es-correo", "password": "MiSecreto-Clave-99"})
    assert r.status_code == 422
    assert "MiSecreto-Clave-99" not in r.text and "no-es-correo" not in r.text


def test_sql_injection_attempt_is_inert(client, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"])
    r = login(client, "ana@acme.co' OR '1'='1", "x' OR '1'='1")
    assert r.status_code in (401, 422)
    assert login(client, "ana@acme.co").status_code == 200


def test_unknown_route_is_json_404(client):
    r = client.get("/api/no-existe")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


def test_audit_chain_is_valid_and_append_only(client, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["owner"])
    login(client, "ana@acme.co")
    login(client, "nadie@acme.co", "Mala-Clave-123!")
    client.get("/api/me/activity")
    s = get_sessionmaker()()
    try:
        ok, broken = verify_audit_chain(s)
        assert ok, f"chain broken at {broken}"
    finally:
        s.close()
    # The application account cannot rewrite or delete history (database triggers)
    with get_engine().connect() as conn:
        with pytest.raises(OperationalError):
            conn.execute(text("UPDATE audit_logs SET outcome='success' WHERE outcome='failure'"))
        conn.rollback()
        with pytest.raises(OperationalError):
            conn.execute(text("DELETE FROM audit_logs"))
        conn.rollback()


def test_own_activity_lists_only_own_actions(app, db):
    from tests.conftest import new_client
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"])
    make_user(db, org, "beto@acme.co", ["member"], full_name="Beto")
    ca, cb = new_client(app), new_client(app)
    login(ca, "ana@acme.co")
    login(cb, "beto@acme.co")
    me_id = ca.get("/api/me").json()["id"]
    acts = ca.get("/api/me/activity").json()
    assert acts and all(a["action"] for a in acts)
    from sqlalchemy import select

    from app.models import AuditLog
    ids = {a["id"] for a in acts}
    rows = db.scalars(select(AuditLog).where(AuditLog.id.in_(ids))).all()
    assert all(r.actor_user_id == me_id for r in rows)
