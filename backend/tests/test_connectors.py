"""Phase 7: meeting platform connectors.

IMPORTANT: these tests replace the network with httpx.MockTransport. They prove CORPUS's own
behavior (OAuth state and PKCE, encryption, consent, permissions, host allowlist, error mapping,
the import pipeline) against responses shaped like the official API documentation. They are NOT a
test against Microsoft, Google or Zoom: no integration is declared working until it has been
exercised with real accounts (see docs/REGISTRO.md, phase 7).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import numpy as np
import pytest
from sqlalchemy import select, text, update

from app.connectors import http as chttp
from app.core.security import utcnow
from app.db.session import get_engine
from app.models import AuditLog, Meeting, MeetingConnection, MeetingConnector, MeetingSegment
from tests.conftest import make_org, make_user
from tests.test_meetings import _as, inline  # noqa: F401  (inline: autouse fixture, local STT stand-in)

SECRET = "app-secret-de-prueba-123"
TEAMS_VTT = """WEBVTT

00:00:01.000 --> 00:00:04.000
<v Laura Gómez>Aprobamos el presupuesto de la fase dos.</v>

00:00:05.000 --> 00:00:09.000
<v Pedro Ruiz>Yo envío el informe de costos el viernes.</v>
"""
JOIN = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc%40thread.v2/0?context=%7b%7d"


class Platform:
    """Answers like the documented APIs. Records every request (to check tokens and parameters)."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.routes: dict[tuple[str, str, str], object] = {}
        self.issued = 0

    def on(self, method: str, host: str, path: str, handler):
        self.routes[(method, host, path)] = handler

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        key = (request.method, request.url.host, request.url.path)
        handler = self.routes.get(key)
        if handler is None:
            return httpx.Response(404, json={"error": {"code": "NotFound"}})
        if isinstance(handler, Exception):
            raise handler
        return handler(request) if callable(handler) else handler

    def token(self, request: httpx.Request) -> httpx.Response:
        self.issued += 1
        return httpx.Response(200, json={"access_token": f"at-{self.issued}", "refresh_token": f"rt-{self.issued}",
                                         "expires_in": 3600, "token_type": "Bearer"})

    def find(self, host: str, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == host and r.url.path == path]


@pytest.fixture
def platform():
    p = Platform()
    chttp.set_transport(httpx.MockTransport(p))
    yield p
    chttp.set_transport(None)


@pytest.fixture
def org(db, app):
    a = make_org(db, "empresa-a", "Empresa A")
    make_user(db, a, "owner@a.co", ["owner"], full_name="Olga Owner")
    make_user(db, a, "admin@a.co", ["admin"], full_name="Adan Admin")
    make_user(db, a, "ana@a.co", ["member"], full_name="Ana Miembro")
    make_user(db, a, "luis@a.co", ["member"], full_name="Luis Miembro")
    b = make_org(db, "empresa-b")
    make_user(db, b, "owner@b.co", ["owner"], full_name="Berta Owner")
    return a


def configure(app, provider, **extra):
    admin = _as(app, "admin@a.co")
    body = {"client_id": f"{provider}-client-id", "client_secret": SECRET, **extra}
    if provider == "teams":
        body.setdefault("tenant", "contoso.onmicrosoft.com")
    r = admin.patch(f"/api/admin/connectors/{provider}", json=body)
    assert r.status_code == 200, r.text
    r = admin.patch(f"/api/admin/connectors/{provider}", json={"enabled": True})
    assert r.status_code == 200, r.text
    return admin


def connect(c, provider, platform, token_host, token_path):
    platform.on("POST", token_host, token_path, platform.token)
    r = c.post(f"/api/connectors/{provider}/authorize")
    assert r.status_code == 200, r.text
    q = parse_qs(urlsplit(r.json()["url"]).query)
    r = c.post("/api/connectors/oauth/complete", json={"state": q["state"][0], "code": "codigo-de-la-plataforma"})
    assert r.status_code == 200, r.text
    return q


def teams_routes(platform, vtt=TEAMS_VTT):
    g = "graph.microsoft.com"
    platform.on("GET", g, "/v1.0/me", httpx.Response(200, json={"displayName": "Ana", "userPrincipalName": "ana@contoso.com"}))
    platform.on("GET", g, "/v1.0/me/calendar/calendarView", httpx.Response(200, json={"value": [
        {"subject": "Comité de compras", "isOnlineMeeting": True, "onlineMeetingProvider": "teamsForBusiness",
         "onlineMeeting": {"joinUrl": JOIN}, "start": {"dateTime": "2026-12-15T15:00:00.0000000", "timeZone": "UTC"},
         "end": {"dateTime": "2026-12-15T16:00:00.0000000", "timeZone": "UTC"}},
        {"subject": "Almuerzo", "isOnlineMeeting": False, "start": {"dateTime": "2026-12-16T17:00:00"}},
        {"subject": "Skype antiguo", "isOnlineMeeting": True, "onlineMeetingProvider": "skypeForBusiness",
         "onlineMeeting": {"joinUrl": "https://join.skype.com/x"}}]}))
    platform.on("GET", g, "/v1.0/me/onlineMeetings", httpx.Response(200, json={"value": [{"id": "MSoxMjM0NTY="}]}))
    platform.on("GET", g, "/v1.0/me/onlineMeetings/MSoxMjM0NTY=/transcripts", httpx.Response(200, json={"value": [
        {"id": "tr-1", "createdDateTime": "2026-12-15T16:01:00Z"}]}))
    platform.on("GET", g, "/v1.0/me/onlineMeetings/MSoxMjM0NTY=/transcripts/tr-1/content",
                httpx.Response(200, content=vtt.encode(), headers={"Content-Type": "text/vtt"}))


IMPORT = {"ref": JOIN, "artifact_id": "tr-1", "kind": "transcripcion", "title": "Comité de compras",
          "scopes": ["transcripcion"], "method": "aviso_plataforma", "confirm": True}


# ---------------------------------------------------------------- configuration

def test_configuration_is_admin_only_and_the_secret_is_write_only(app, db, org, platform):
    member = _as(app, "ana@a.co")
    assert member.get("/api/admin/connectors").status_code == 403
    assert member.patch("/api/admin/connectors/zoom", json={"enabled": True}).status_code == 403

    admin = _as(app, "admin@a.co")
    r = admin.patch("/api/admin/connectors/teams", json={"enabled": True})
    assert r.status_code == 409 and r.json()["error"]["code"] == "connector_not_configured"
    r = admin.patch("/api/admin/connectors/teams", json={"tenant": "common"})
    assert r.json()["error"]["code"] == "invalid_tenant"
    r = admin.patch("/api/admin/connectors/meet", json={"import_recordings": True})
    assert r.json()["error"]["code"] == "recordings_unsupported"
    r = admin.patch("/api/admin/connectors/teams", json={"organization_id": "otra"})
    assert r.status_code == 422

    configure(app, "teams")
    listed = {c["provider"]: c for c in admin.get("/api/admin/connectors").json()}
    t = listed["teams"]
    assert t["enabled"] and t["configured"] and t["has_secret"] and t["client_id"] == "teams-client-id"
    assert t["redirect_uri"].endswith("/integraciones/callback")
    assert t["last_success_at"] is None and t["last_check_at"] is None      # never proven against Microsoft
    assert SECRET not in json.dumps(listed)
    stored = db.scalar(select(MeetingConnector.client_secret_enc).where(MeetingConnector.provider == "teams"))
    assert stored.startswith("v1:") and SECRET not in stored
    logs = json.dumps([r.details for r in db.scalars(select(AuditLog).where(AuditLog.action == "integrations.update"))])
    assert SECRET not in logs and "client_secret" in logs

    # Another organization sees its own (empty) configuration and cannot use Empresa A's.
    other = _as(app, "owner@b.co")
    assert not any(c["configured"] for c in other.get("/api/admin/connectors").json())
    r = other.post("/api/connectors/teams/authorize")
    assert r.status_code == 409 and r.json()["error"]["code"] == "connector_disabled"
    # Every person sees which integrations exist, honestly marked.
    people = {c["provider"]: c for c in member.get("/api/connectors").json()}
    assert people["teams"]["available"] and not people["teams"]["verified"]
    assert not people["zoom"]["available"] and people["meet"]["capabilities"]["recording"] is False
    assert all(c["capabilities"]["live"] is False and c["capabilities"]["live_reason"] for c in people.values())


# ---------------------------------------------------------------- authorization

def test_oauth_uses_pkce_and_a_single_use_state_bound_to_the_session(app, db, org, platform):
    configure(app, "teams")
    platform.on("POST", "login.microsoftonline.com", "/contoso.onmicrosoft.com/oauth2/v2.0/token", platform.token)
    teams_routes(platform)
    ana = _as(app, "ana@a.co")
    url = ana.post("/api/connectors/teams/authorize").json()["url"]
    parts = urlsplit(url)
    q = parse_qs(parts.query)
    assert parts.netloc == "login.microsoftonline.com" and parts.path == "/contoso.onmicrosoft.com/oauth2/v2.0/authorize"
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == ["teams-client-id"]
    assert "OnlineMeetingTranscript.Read.All" in q["scope"][0] and "OnlineMeetingRecording" not in q["scope"][0]
    assert "client_secret" not in url and SECRET not in url
    state = q["state"][0]

    # Another person, or the same person in another session, cannot finish it.
    luis = _as(app, "luis@a.co")
    assert luis.post("/api/connectors/oauth/complete", json={"state": state, "code": "x"}).json()["error"]["code"] == "invalid_state"
    ana2 = _as(app, "ana@a.co")
    assert ana2.post("/api/connectors/oauth/complete", json={"state": state, "code": "x"}).status_code == 400

    # Those attempts did not consume it... but the state is only valid for the original session.
    r = ana.post("/api/connectors/oauth/complete", json={"state": state, "code": "codigo"})
    assert r.status_code == 200, r.text
    assert r.json()["account"] == "ana@contoso.com"
    sent = parse_qs(platform.find("login.microsoftonline.com", "/contoso.onmicrosoft.com/oauth2/v2.0/token")[0].content.decode())
    challenge = base64.urlsafe_b64encode(hashlib.sha256(sent["code_verifier"][0].encode()).digest()).rstrip(b"=").decode()
    assert challenge == q["code_challenge"][0]
    assert sent["client_secret"] == [SECRET] and sent["code"] == ["codigo"]
    assert sent["redirect_uri"] == [q["redirect_uri"][0]]
    # Single use.
    assert ana.post("/api/connectors/oauth/complete", json={"state": state, "code": "codigo"}).status_code == 400

    conn = db.scalar(select(MeetingConnection))
    assert conn.status == "active" and conn.access_token_enc.startswith("v1:") and "at-1" not in conn.access_token_enc
    assert "rt-1" not in (conn.refresh_token_enc or "")
    with get_engine().connect() as x:
        dump = json.dumps([list(r) for r in x.execute(text("SELECT * FROM meeting_connections"))], default=str)
    assert "at-1" not in dump and "rt-1" not in dump

    # The person declined at the platform: nothing is connected.
    url = luis.post("/api/connectors/teams/authorize").json()["url"]
    st = parse_qs(urlsplit(url).query)["state"][0]
    r = luis.post("/api/connectors/oauth/complete", json={"state": st, "error": "access_denied"})
    assert r.json()["error"]["code"] == "oauth_declined"
    assert {c["provider"]: c for c in luis.get("/api/connectors").json()}["teams"]["connection"] is None


# ---------------------------------------------------------------- Teams import

def test_teams_transcript_import_goes_through_consent_and_the_meeting_pipeline(app, db, org, platform):
    configure(app, "teams")
    teams_routes(platform)
    ana = _as(app, "ana@a.co")
    connect(ana, "teams", platform, "login.microsoftonline.com", "/contoso.onmicrosoft.com/oauth2/v2.0/token")

    remote = ana.get("/api/connectors/teams/meetings?days=30").json()
    assert [m["title"] for m in remote] == ["Comité de compras"]          # only Teams online meetings
    assert remote[0]["artifacts"] is None
    arts = ana.get("/api/connectors/teams/artifacts", params={"ref": JOIN}).json()
    assert arts == [{"id": "tr-1", "kind": "transcripcion", "label": "Transcripción de Teams 2026-12-15 16:01",
                     "format": "vtt", "ready": True, "size_bytes": None}]
    lookup = platform.find("graph.microsoft.com", "/v1.0/me/onlineMeetings")[0]
    assert lookup.url.params["$filter"] == f"JoinWebUrl eq '{JOIN}'"
    assert all(r.headers["Authorization"] == "Bearer at-1" for r in platform.requests if r.url.host == "graph.microsoft.com")

    # Consent must cover what is imported; nothing is created otherwise.
    r = ana.post("/api/connectors/teams/import", json={**IMPORT, "scopes": ["analisis_ia"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "consent_required"
    assert db.scalar(select(Meeting)) is None

    r = ana.post("/api/connectors/teams/import", json=IMPORT)
    assert r.status_code == 201, r.text
    mid = r.json()["meeting_id"]
    m = ana.get(f"/api/meetings/{mid}").json()
    assert m["platform"] == "teams" and m["modality"] == "virtual"
    assert m["status"] == "lista" and m["role"] == "owner"
    assert {p["name"] for p in m["participants"]} == {"Laura Gómez", "Pedro Ruiz"}
    assert m["consents"][0]["method"] == "aviso_plataforma"
    segs = ana.get(f"/api/meetings/{mid}/segments").json()
    assert [s["speaker"] for s in segs] == ["Laura Gómez", "Pedro Ruiz"]
    db.rollback()   # fresh snapshot (REPEATABLE READ)
    assert db.scalar(select(MeetingConnector.last_success_at).where(MeetingConnector.provider == "teams")) is not None

    # Not twice, and nobody else sees it.
    r = ana.post("/api/connectors/teams/import", json=IMPORT)
    assert r.json()["error"]["code"] == "already_imported" and r.json()["error"]["details"]["meeting_id"] == mid
    assert _as(app, "luis@a.co").get(f"/api/meetings/{mid}").status_code == 404
    assert _as(app, "admin@a.co").get(f"/api/meetings/{mid}").status_code == 404
    # After deleting the meeting it can be imported again.
    assert ana.delete(f"/api/meetings/{mid}").status_code == 200
    assert ana.post("/api/connectors/teams/import", json=IMPORT).status_code == 201

    # Luis has not connected his account: he cannot use Ana's.
    r = _as(app, "luis@a.co").get("/api/connectors/teams/meetings")
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_connected"


def test_teams_without_speaker_attribution_uses_the_unattributed_format(app, db, org, platform):
    configure(app, "teams")
    teams_routes(platform)
    path = "/v1.0/me/onlineMeetings/MSoxMjM0NTY=/transcripts/tr-1/content"

    def content(request):
        if request.headers.get("Accept") == "application/vnd.microsoft.graph.transcript+text":
            return httpx.Response(200, content=b"[00:00:01] Aprobamos el presupuesto.\n[00:00:05] Enviamos el informe.\n")
        return httpx.Response(403, json={"error": {"code": "Forbidden", "message": "nope",
                                                   "innerError": {"code": "SpeakerAttributionNotAllowed"}}})

    platform.on("GET", "graph.microsoft.com", path, content)
    ana = _as(app, "ana@a.co")
    connect(ana, "teams", platform, "login.microsoftonline.com", "/contoso.onmicrosoft.com/oauth2/v2.0/token")
    r = ana.post("/api/connectors/teams/import", json=IMPORT)
    assert r.status_code == 201, r.text
    segs = ana.get(f"/api/meetings/{r.json()['meeting_id']}/segments").json()
    assert {s["speaker"] for s in segs} == {"Hablante no identificado"}
    assert "Aprobamos el presupuesto." in segs[0]["text"] and "Enviamos el informe." in segs[-1]["text"]


def test_platform_errors_are_mapped_and_never_echo_the_platform_body(app, db, org, platform):
    configure(app, "teams")
    teams_routes(platform)
    ana = _as(app, "ana@a.co")
    connect(ana, "teams", platform, "login.microsoftonline.com", "/contoso.onmicrosoft.com/oauth2/v2.0/token")
    g, path = "graph.microsoft.com", "/v1.0/me/onlineMeetings/MSoxMjM0NTY=/transcripts"
    cases = [
        (httpx.Response(403, json={"error": {"code": "Forbidden", "message": "dato-interno-xyz",
                                             "innerError": {"code": "GraphAccessToTranscriptsDisabled"}}}),
         409, "platform_permission", "GraphAccessToTranscriptsDisabled"),
        (httpx.Response(429, json={"error": {"code": "TooManyRequests"}}, headers={"Retry-After": "5"}),
         429, "platform_rate_limited", "TooManyRequests"),
        (httpx.Response(503, text="<html>dato-interno-xyz</html>"), 502, "platform_unavailable", None),
        (httpx.ConnectTimeout("timeout"), 504, "platform_timeout", None),
        (httpx.ConnectError("refused"), 502, "platform_unreachable", None),
    ]
    for resp, status, code, pcode in cases:
        platform.on("GET", g, path, resp)
        r = ana.get("/api/connectors/teams/artifacts", params={"ref": JOIN})
        assert r.status_code == status, (code, r.text)
        err = r.json()["error"]
        assert err["code"] == code and err.get("details", {}).get("platform_code") == pcode
        assert "dato-interno-xyz" not in r.text
    # A reference that is not a Teams URL is refused before calling Microsoft.
    before = len(platform.requests)
    r = ana.get("/api/connectors/teams/artifacts", params={"ref": "javascript:alert(1)"})
    assert r.json()["error"]["code"] == "invalid_reference" and len(platform.requests) == before
    fails = list(db.scalars(select(AuditLog).where(AuditLog.action == "integrations.call", AuditLog.outcome == "failure")))
    assert len(fails) == 6 and "dato-interno-xyz" not in json.dumps([f.details for f in fails])


# ---------------------------------------------------------------- tokens

def test_expired_tokens_are_refreshed_and_a_refused_refresh_asks_to_reconnect(app, db, org, platform):
    configure(app, "zoom")
    platform.on("GET", "api.zoom.us", "/v2/users/me", httpx.Response(200, json={"email": "ana@empresa.co"}))
    platform.on("GET", "api.zoom.us", "/v2/users/me/recordings", httpx.Response(200, json={"meetings": []}))
    ana = _as(app, "ana@a.co")
    connect(ana, "zoom", platform, "zoom.us", "/oauth/token")
    exchange = platform.find("zoom.us", "/oauth/token")[0]
    basic = base64.b64encode(f"zoom-client-id:{SECRET}".encode()).decode()
    assert exchange.headers["Authorization"] == f"Basic {basic}"         # Zoom: client credentials as Basic
    assert "client_secret" not in exchange.content.decode()

    db.execute(update(MeetingConnection).values(expires_at=utcnow() - timedelta(minutes=1)))
    db.commit()
    assert ana.get("/api/connectors/zoom/meetings").status_code == 200
    refresh = parse_qs(platform.find("zoom.us", "/oauth/token")[1].content.decode())
    assert refresh["grant_type"] == ["refresh_token"] and refresh["refresh_token"] == ["rt-1"]
    listing = platform.find("api.zoom.us", "/v2/users/me/recordings")[0]
    assert listing.headers["Authorization"] == "Bearer at-2"               # the rotated token is used and kept

    db.rollback()   # fresh snapshot (REPEATABLE READ)
    db.execute(update(MeetingConnection).values(expires_at=utcnow() - timedelta(minutes=1)))
    db.commit()
    platform.on("POST", "zoom.us", "/oauth/token", httpx.Response(400, json={"error": "invalid_grant"}))
    r = ana.get("/api/connectors/zoom/meetings")
    assert r.status_code == 409 and r.json()["error"]["code"] == "reconnect_required"
    db.rollback()   # fresh snapshot (REPEATABLE READ)
    conn = db.scalar(select(MeetingConnection))
    assert conn.status == "expired" and conn.access_token_enc is None and conn.refresh_token_enc is None
    zoom = {c["provider"]: c for c in ana.get("/api/connectors").json()}["zoom"]
    assert zoom["connection"]["status"] == "expired"


def test_disconnect_revokes_and_changing_the_app_invalidates_connections(app, db, org, platform):
    admin = configure(app, "zoom")
    platform.on("GET", "api.zoom.us", "/v2/users/me", httpx.Response(200, json={"email": "ana@empresa.co"}))
    platform.on("POST", "zoom.us", "/oauth/revoke", httpx.Response(200, json={"status": "success"}))
    ana = _as(app, "ana@a.co")
    connect(ana, "zoom", platform, "zoom.us", "/oauth/token")
    r = ana.delete("/api/connectors/zoom/connection")
    assert r.status_code == 200 and r.json()["message"] == "Cuenta desconectada."
    assert parse_qs(platform.find("zoom.us", "/oauth/revoke")[0].content.decode())["token"] == ["rt-1"]
    assert db.scalar(select(MeetingConnection)) is None

    connect(ana, "zoom", platform, "zoom.us", "/oauth/token")
    assert admin.get("/api/admin/connectors").json()[2]["active_connections"] == 1
    admin.patch("/api/admin/connectors/zoom", json={"client_secret": "otro-secreto-distinto"})
    db.rollback()   # fresh snapshot (REPEATABLE READ)
    conn = db.scalar(select(MeetingConnection))
    assert conn.status == "revoked" and conn.access_token_enc is None
    r = ana.get("/api/connectors/zoom/meetings")
    assert r.json()["error"]["code"] == "not_connected"
    # Disabling the integration stops every use.
    admin.patch("/api/admin/connectors/zoom", json={"enabled": False})
    assert ana.post("/api/connectors/zoom/authorize").json()["error"]["code"] == "connector_disabled"


# ---------------------------------------------------------------- Google Meet

def test_meet_transcript_entries_keep_platform_times_and_names(app, db, org, platform):
    configure(app, "meet")
    api = "meet.googleapis.com"
    platform.on("GET", "openidconnect.googleapis.com", "/v1/userinfo", httpx.Response(200, json={"email": "ana@a.co"}))
    platform.on("GET", api, "/v2/conferenceRecords", httpx.Response(200, json={"conferenceRecords": [
        {"name": "conferenceRecords/rec-1", "startTime": "2026-12-18T14:00:00.123456Z",
         "endTime": "2026-12-18T14:40:00Z", "space": "spaces/abc"}]}))
    platform.on("GET", api, "/v2/conferenceRecords/rec-1/transcripts", httpx.Response(200, json={"transcripts": [
        {"name": "conferenceRecords/rec-1/transcripts/t-1", "state": "FILE_GENERATED"}]}))

    def entries(request):
        if request.url.params.get("pageToken") == "p2":
            return httpx.Response(200, json={"transcriptEntries": [
                {"participant": "conferenceRecords/rec-1/participants/p-2", "text": "Pendiente <v X> el contrato -->",
                 "startTime": "2026-12-18T14:00:12.500Z", "endTime": "2026-12-18T14:00:15Z"}]})
        return httpx.Response(200, json={"transcriptEntries": [
            {"participant": "conferenceRecords/rec-1/participants/p-1", "text": "Abrimos la revisión trimestral.",
             "startTime": "2026-12-18T14:00:02Z", "endTime": "2026-12-18T14:00:06Z"}], "nextPageToken": "p2"})

    platform.on("GET", api, "/v2/conferenceRecords/rec-1/transcripts/t-1/entries", entries)
    platform.on("GET", api, "/v2/conferenceRecords/rec-1/participants", httpx.Response(200, json={"participants": [
        {"name": "conferenceRecords/rec-1/participants/p-1", "signedinUser": {"user": "users/1", "displayName": "Marta Díaz"}},
        {"name": "conferenceRecords/rec-1/participants/p-2", "anonymousUser": {"displayName": "Invitado Externo"}}]}))
    ana = _as(app, "ana@a.co")
    q = connect(ana, "meet", platform, "oauth2.googleapis.com", "/token")
    assert q["scope"] == ["openid email https://www.googleapis.com/auth/meetings.space.readonly"]
    assert q["access_type"] == ["offline"] and q["code_challenge_method"] == ["S256"]

    remote = ana.get("/api/connectors/meet/meetings").json()
    assert remote[0]["ref"] == "conferenceRecords/rec-1"
    flt = platform.find(api, "/v2/conferenceRecords")[0].url.params["filter"]
    assert flt.startswith('start_time>="') and ' AND start_time<="' in flt
    arts = ana.get("/api/connectors/meet/artifacts", params={"ref": "conferenceRecords/rec-1"}).json()
    assert [a["kind"] for a in arts] == ["transcripcion"] and arts[0]["ready"]
    assert ana.get("/api/connectors/meet/artifacts", params={"ref": "../../v1/users"}).json()["error"]["code"] == "invalid_reference"

    r = ana.post("/api/connectors/meet/import", json={**IMPORT, "ref": "conferenceRecords/rec-1", "artifact_id": "t-1",
                                                      "title": "Revisión trimestral"})
    assert r.status_code == 201, r.text
    segs = ana.get(f"/api/meetings/{r.json()['meeting_id']}/segments").json()
    assert [(s["speaker"], s["start_ms"]) for s in segs] == [("Marta Díaz", 0), ("Invitado Externo", 10500)]
    assert segs[1]["text"] == "Pendiente ‹v X› el contrato -›"            # spoken text cannot inject cue syntax
    r = ana.post("/api/connectors/meet/import", json={**IMPORT, "ref": "conferenceRecords/rec-1", "artifact_id": "t-1",
                                                      "kind": "grabacion", "scopes": ["grabacion", "transcripcion"]})
    assert r.json()["error"]["code"] == "recordings_disabled"


# ---------------------------------------------------------------- Zoom

def m4a(seconds=1.0) -> bytes:
    import av
    buf = io.BytesIO()
    with av.open(buf, "w", format="ipod") as out:
        stream = out.add_stream("aac", rate=16000)
        stream.codec_context.layout = "mono"
        t = np.arange(int(seconds * 16000)) / 16000
        pcm = (np.sin(2 * np.pi * 440 * t) * 0.3).astype(np.float32).reshape(1, -1)
        frame = av.AudioFrame.from_ndarray(pcm, format="flt", layout="mono")
        frame.sample_rate = 16000
        for packet in stream.encode(frame):
            out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)
    return buf.getvalue()


def zoom_routes(platform, download_url="https://us06web.zoom.us/rec/download/abc"):
    files = [{"id": "f-vtt", "file_type": "TRANSCRIPT", "file_extension": "VTT", "recording_type": "audio_transcript",
              "status": "completed", "download_url": "https://us06web.zoom.us/rec/download/vtt"},
             {"id": "f-m4a", "file_type": "M4A", "file_extension": "M4A", "recording_type": "audio_only",
              "status": "completed", "file_size": 2048, "download_url": download_url},
             {"id": "f-mp4", "file_type": "MP4", "status": "completed", "download_url": "https://us06web.zoom.us/x"}]
    platform.on("GET", "api.zoom.us", "/v2/users/me", httpx.Response(200, json={"email": "ana@empresa.co"}))
    platform.on("GET", "api.zoom.us", "/v2/users/me/recordings", httpx.Response(200, json={"meetings": [
        {"uuid": "/ab//cd==", "topic": "Junta directiva", "start_time": "2026-12-10T13:00:00Z", "duration": 45,
         "recording_files": files}]}))
    platform.on("GET", "api.zoom.us", "/v2/meetings/%2Fab%2F%2Fcd%3D%3D/recordings",
                httpx.Response(200, json={"recording_files": files}))
    platform.on("GET", "us06web.zoom.us", "/rec/download/vtt", httpx.Response(200, content=(
        "WEBVTT\n\n1\n00:00:01.000 --> 00:00:03.000\nLaura: Se aprueba el acta.\n").encode()))


def test_zoom_recordings_need_the_organization_opt_in_and_come_only_from_zoom(app, db, org, platform, inline):  # noqa: F811
    admin = configure(app, "zoom")
    zoom_routes(platform)
    ana = _as(app, "ana@a.co")
    connect(ana, "zoom", platform, "zoom.us", "/oauth/token")
    remote = ana.get("/api/connectors/zoom/meetings").json()
    assert remote[0]["title"] == "Junta directiva" and [a["kind"] for a in remote[0]["artifacts"]] == ["transcripcion"]

    r = ana.post("/api/connectors/zoom/import", json={**IMPORT, "ref": "/ab//cd==", "artifact_id": "f-vtt"})
    assert r.status_code == 201, r.text
    segs = ana.get(f"/api/meetings/{r.json()['meeting_id']}/segments").json()
    assert segs[0]["speaker"] == "Laura" and segs[0]["text"] == "Se aprueba el acta."
    rec = {**IMPORT, "ref": "/ab//cd==", "artifact_id": "f-m4a", "kind": "grabacion", "scopes": ["grabacion", "transcripcion"]}
    assert ana.post("/api/connectors/zoom/import", json=rec).json()["error"]["code"] == "recordings_disabled"

    admin.patch("/api/admin/connectors/zoom", json={"import_recordings": True})
    assert [a["kind"] for a in ana.get("/api/connectors/zoom/meetings").json()[0]["artifacts"]] == ["transcripcion", "grabacion"]
    audio = m4a()
    seen_auth = []

    def download(request):
        seen_auth.append(request.headers.get("Authorization"))
        return httpx.Response(302, headers={"Location": "https://ssrweb.zoom.us/file/abc?sig=1"})

    def signed(request):
        seen_auth.append(request.headers.get("Authorization"))
        return httpx.Response(200, content=audio)

    platform.on("GET", "us06web.zoom.us", "/rec/download/abc", download)
    platform.on("GET", "ssrweb.zoom.us", "/file/abc", signed)
    r = ana.post("/api/connectors/zoom/import", json={**rec, "scopes": ["transcripcion"]})
    assert r.json()["error"]["code"] == "consent_required"
    r = ana.post("/api/connectors/zoom/import", json=rec)
    assert r.status_code == 201, r.text
    assert seen_auth[0].startswith("Bearer ") and seen_auth[1] is None    # the token never leaves the first host
    detail = ana.get(f"/api/meetings/{r.json()['meeting_id']}").json()
    assert detail["files"][0]["kind"] == "audio" and detail["status"] == "lista"
    assert inline.calls, "the downloaded recording went through local transcription"


def test_zoom_download_links_outside_zoom_are_refused(app, db, org, platform):
    admin = configure(app, "zoom")
    admin.patch("/api/admin/connectors/zoom", json={"import_recordings": True})
    zoom_routes(platform, download_url="https://evil.example.com/steal")
    ana = _as(app, "ana@a.co")
    connect(ana, "zoom", platform, "zoom.us", "/oauth/token")
    rec = {**IMPORT, "ref": "/ab//cd==", "artifact_id": "f-m4a", "kind": "grabacion", "scopes": ["grabacion", "transcripcion"]}
    r = ana.post("/api/connectors/zoom/import", json=rec)
    assert r.status_code == 502 and r.json()["error"]["code"] == "platform_bad_response"
    assert not any(req.url.host == "evil.example.com" for req in platform.requests)
    zoom_routes(platform)
    platform.on("GET", "us06web.zoom.us", "/rec/download/abc",
                httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data"}))
    r = ana.post("/api/connectors/zoom/import", json=rec)
    assert r.status_code == 502
    assert not any(req.url.host == "169.254.169.254" for req in platform.requests)
    assert db.scalar(select(Meeting)) is None


def test_downloads_have_a_size_limit(app, db, org, platform, monkeypatch):
    from app.core.config import get_settings
    configure(app, "zoom")
    zoom_routes(platform)
    monkeypatch.setattr(get_settings(), "max_transcript_bytes", 20)
    ana = _as(app, "ana@a.co")
    connect(ana, "zoom", platform, "zoom.us", "/oauth/token")
    r = ana.post("/api/connectors/zoom/import", json={**IMPORT, "ref": "/ab//cd==", "artifact_id": "f-vtt"})
    assert r.status_code == 413 and r.json()["error"]["code"] == "platform_file_too_large"


# ---------------------------------------------------------------- administrator check

def test_administrator_check_records_a_real_call_result(app, db, org, platform):
    admin = configure(app, "zoom")
    platform.on("GET", "api.zoom.us", "/v2/users/me", httpx.Response(200, json={"email": "admin@empresa.co"}))
    platform.on("GET", "api.zoom.us", "/v2/users/me/recordings", httpx.Response(200, json={"meetings": []}))
    r = admin.post("/api/admin/connectors/zoom/check")
    assert r.json()["error"]["code"] == "not_connected"
    connect(admin, "zoom", platform, "zoom.us", "/oauth/token")
    r = admin.post("/api/admin/connectors/zoom/check")
    assert r.status_code == 200 and r.json() == {"account": "admin@empresa.co", "meetings": 0}
    z = admin.get("/api/admin/connectors").json()[2]
    assert z["last_check_ok"] is True and z["last_check_at"]
    platform.on("GET", "api.zoom.us", "/v2/users/me/recordings", httpx.Response(403, json={"code": 124, "message": "x"}))
    assert admin.post("/api/admin/connectors/zoom/check").status_code == 409
    z = admin.get("/api/admin/connectors").json()[2]
    assert z["last_check_ok"] is False and z["last_error_code"] == "platform_permission"
    assert _as(app, "ana@a.co").post("/api/admin/connectors/zoom/check").status_code == 403
