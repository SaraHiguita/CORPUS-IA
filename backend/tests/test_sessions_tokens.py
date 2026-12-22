from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import select

from app.core.config import get_settings
from app.models import SecurityEvent, UserSession
from tests.conftest import login, make_org, make_user, new_client


def _setup(client, db):
    org = make_org(db, "acme")
    m = make_user(db, org, "ana@acme.co", ["member"])
    login(client, "ana@acme.co")
    return org, m


def test_refresh_rotates_tokens(client, db):
    _setup(client, db)
    old_refresh = client.cookies.get("corpus_refresh")
    r = client.post("/api/auth/refresh")
    assert r.status_code == 200
    assert client.cookies.get("corpus_refresh") != old_refresh
    assert client.get("/api/me").status_code == 200


def test_refresh_token_reuse_revokes_whole_session(app, client, db):
    _setup(client, db)
    stolen = client.cookies.get("corpus_refresh")
    assert client.post("/api/auth/refresh").status_code == 200   # legitimate rotation
    attacker = new_client(app)
    attacker.cookies.set("corpus_refresh", stolen)
    assert attacker.post("/api/auth/refresh").status_code == 401  # replay of the old token
    # The legitimate user's session is now revoked too
    assert client.get("/api/me").status_code == 401
    session = db.scalar(select(UserSession))
    db.refresh(session)
    assert session.revoked_reason == "refresh_reuse"
    assert db.scalar(select(SecurityEvent).where(SecurityEvent.event_type == "refresh_token_reuse"))


def _forge(claims: dict, secret: str | None = None) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    base = {"iss": s.jwt_issuer, "aud": s.jwt_audience, "iat": now, "exp": now + timedelta(minutes=5),
            "jti": "x", "pur": "access"}
    return jwt.encode({**base, **claims}, secret or s.jwt_secret.get_secret_value(), algorithm="HS256")


def _unsigned(claims: dict) -> str:
    import base64
    import json
    s = get_settings()
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    payload = {"iss": s.jwt_issuer, "aud": s.jwt_audience, "iat": 1, "exp": 4102444800, "jti": "x", **claims}
    return f"{enc({'alg': 'none', 'typ': 'JWT'})}.{enc(payload)}."


def test_rejects_forged_expired_and_misused_tokens(app, client, db):
    org, m = _setup(client, db)
    sid = db.scalar(select(UserSession.id))
    good = {"sub": m.user_id, "sid": sid, "org": org.id}
    cases = {
        "otra clave": _forge(good, secret="x" * 64),
        "vencido": _forge({**good, "exp": datetime.now(UTC) - timedelta(minutes=1)}),
        "audiencia": _forge({**good, "aud": "otra-app"}),
        "proposito mfa": _forge({**good, "pur": "mfa"}),
        "alg none": _unsigned({**good, "pur": "access"}),
        "basura": "a.b.c",
    }
    for name, token in cases.items():
        c = new_client(app)
        c.cookies.set("corpus_access", token)
        assert c.get("/api/me").status_code == 401, name


def test_revoke_specific_and_other_sessions(app, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"])
    c1, c2, c3 = new_client(app), new_client(app), new_client(app)
    for c in (c1, c2, c3):
        login(c, "ana@acme.co")
    sessions = c1.get("/api/me/sessions").json()
    assert len(sessions) == 3 and sum(s["current"] for s in sessions) == 1
    target = next(s["id"] for s in sessions if not s["current"])
    assert c1.delete(f"/api/me/sessions/{target}").status_code == 200
    assert c1.post("/api/me/sessions/revoke-others").status_code == 200
    assert c1.get("/api/me").status_code == 200
    assert c2.get("/api/me").status_code == 401 and c3.get("/api/me").status_code == 401


def test_cannot_revoke_someone_elses_session(app, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"])
    make_user(db, org, "beto@acme.co", ["member"], full_name="Beto")
    ca, cb = new_client(app), new_client(app)
    login(ca, "ana@acme.co")
    login(cb, "beto@acme.co")
    beto_sid = cb.get("/api/me/sessions").json()[0]["id"]
    assert ca.delete(f"/api/me/sessions/{beto_sid}").status_code == 404
    assert cb.get("/api/me").status_code == 200
