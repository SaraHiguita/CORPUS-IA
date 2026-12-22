from sqlalchemy import select

from app.models import SecurityEvent, User
from tests.conftest import PASSWORD, login, make_org, make_user, new_client


def test_login_sets_hardened_cookies_and_me_works(client, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["owner"])
    r = login(client, "ana@acme.co")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    set_cookies = r.headers.get_list("set-cookie")
    access = next(c for c in set_cookies if c.startswith("corpus_access="))
    refresh = next(c for c in set_cookies if c.startswith("corpus_refresh="))
    for c in (access, refresh):
        low = c.lower()
        assert "httponly" in low and "secure" in low and "samesite=strict" in low
    assert "path=/api/auth" in refresh.lower()
    me = client.get("/api/me").json()
    assert me["email"] == "ana@acme.co" and me["organization"]["slug"] == "acme"
    assert "users:manage" in me["permissions"]


def test_unknown_email_and_wrong_password_are_indistinguishable(client, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"])
    a = login(client, "nadie@acme.co")
    b = login(client, "ana@acme.co", "Incorrecta-123!")
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["code"] == b.json()["error"]["code"] == "invalid_credentials"
    assert a.json()["error"]["message"] == b.json()["error"]["message"]


def test_progressive_lockout_blocks_even_correct_password(client, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"])
    for _ in range(5):
        assert login(client, "ana@acme.co", "Mala-Clave-000!").status_code == 401
    assert login(client, "ana@acme.co", PASSWORD).status_code == 401
    user = db.scalar(select(User).where(User.email == "ana@acme.co"))
    assert user.locked_until is not None
    ev = db.scalar(select(SecurityEvent).where(SecurityEvent.event_type == "account_locked"))
    assert ev is not None and ev.organization_id == org.id


def test_ip_rate_limit_on_login(client, db):
    for i in range(20):
        login(client, f"x{i}@nadie.co", "Cualquier-1234!")
    r = login(client, "x@nadie.co", "Cualquier-1234!")
    assert r.status_code == 429


def test_csrf_required_on_state_changing_requests(app, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"])
    from fastapi.testclient import TestClient
    raw = TestClient(app, base_url="https://testserver")
    r = raw.post("/api/auth/login", json={"email": "ana@acme.co", "password": PASSWORD})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"
    raw.get("/api/auth/csrf")
    r = raw.post("/api/auth/login", json={"email": "ana@acme.co", "password": PASSWORD},
                 headers={"X-CSRF-Token": "otro-valor"})
    assert r.status_code == 403


def test_logout_revokes_session(client, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"])
    login(client, "ana@acme.co")
    access = client.cookies.get("corpus_access")
    assert client.post("/api/auth/logout").status_code == 200
    # Reusing the old access token after logout must fail (server-side revocation)
    other = new_client(client.app)
    other.cookies.set("corpus_access", access)
    assert other.get("/api/me").status_code == 401


def test_must_change_password_gate(client, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["owner"], must_change=True)
    login(client, "ana@acme.co")
    assert client.get("/api/me").status_code == 200
    r = client.get("/api/admin/users")
    assert r.status_code == 403 and r.json()["error"]["code"] == "password_change_required"
    weak = client.post("/api/me/password", json={"current_password": PASSWORD, "new_password": "corta"})
    assert weak.status_code == 400 and weak.json()["error"]["code"] == "weak_password"
    ok = client.post("/api/me/password", json={"current_password": PASSWORD, "new_password": "Nueva-Clave-Fuerte-77"})
    assert ok.status_code == 200
    assert client.get("/api/admin/users").status_code == 200


def test_suspended_membership_cannot_login(client, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"], status="suspended")
    assert login(client, "ana@acme.co").status_code == 401


def test_password_change_revokes_other_sessions(app, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"])
    c1, c2 = new_client(app), new_client(app)
    login(c1, "ana@acme.co")
    login(c2, "ana@acme.co")
    r = c1.post("/api/me/password", json={"current_password": PASSWORD, "new_password": "Otra-Clave-Fuerte-88"})
    assert r.status_code == 200
    assert c1.get("/api/me").status_code == 200
    assert c2.get("/api/me").status_code == 401
