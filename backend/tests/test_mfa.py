import time

import pyotp
from sqlalchemy import select

from app.models import User
from tests.conftest import PASSWORD, login, make_org, make_user, new_client


def _enable_mfa(client):
    setup = client.post("/api/me/mfa/setup").json()
    secret = setup["secret"]
    assert setup["otpauth_uri"].startswith("otpauth://totp/")
    r = client.post("/api/me/mfa/enable", json={"code": pyotp.TOTP(secret).now()})
    assert r.status_code == 200
    codes = r.json()["recovery_codes"]
    assert len(codes) == 10
    return secret, codes


def _wait_next_step():
    time.sleep(30 - (time.time() % 30) + 0.5)


def test_mfa_full_flow_with_replay_protection(app, client, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"])
    login(client, "ana@acme.co")
    secret, codes = _enable_mfa(client)

    user = db.scalar(select(User).where(User.email == "ana@acme.co"))
    assert user.mfa_enabled and secret not in (user.mfa_secret_enc or "")   # stored encrypted

    c = new_client(app)
    assert login(c, "ana@acme.co").json() == {"status": "mfa_required"}
    assert c.get("/api/me").status_code == 401                               # no session yet
    assert c.post("/api/auth/mfa", json={"code": "000000"}).status_code == 401

    _wait_next_step()  # the enabling code's step was consumed; use a fresh one
    code = pyotp.TOTP(secret).now()
    assert c.post("/api/auth/mfa", json={"code": code}).status_code == 200
    assert c.get("/api/me").json()["mfa_enabled"] is True

    # Replaying the same code in another login must fail
    c2 = new_client(app)
    login(c2, "ana@acme.co")
    assert c2.post("/api/auth/mfa", json={"code": code}).status_code == 401

    # Recovery code works exactly once
    c3 = new_client(app)
    login(c3, "ana@acme.co")
    assert c3.post("/api/auth/mfa", json={"code": codes[0]}).status_code == 200
    c4 = new_client(app)
    login(c4, "ana@acme.co")
    assert c4.post("/api/auth/mfa", json={"code": codes[0]}).status_code == 401


def test_mfa_challenge_requires_cookie_and_password_step(app, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"])
    c = new_client(app)
    assert c.post("/api/auth/mfa", json={"code": "123456"}).status_code == 401


def test_disable_mfa_requires_password_and_code(app, client, db):
    org = make_org(db, "acme")
    make_user(db, org, "ana@acme.co", ["member"])
    login(client, "ana@acme.co")
    secret, codes = _enable_mfa(client)
    bad = client.post("/api/me/mfa/disable", json={"password": "Mala-Clave-0000", "code": codes[1]})
    assert bad.status_code == 400
    ok = client.post("/api/me/mfa/disable", json={"password": PASSWORD, "code": codes[2]})
    assert ok.status_code == 200
    assert client.get("/api/me").json()["mfa_enabled"] is False
