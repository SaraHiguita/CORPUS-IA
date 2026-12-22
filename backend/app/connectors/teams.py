"""Microsoft Teams through Microsoft Graph v1.0, delegated permissions (the signed-in person).

Official endpoints used (learn.microsoft.com, read 2026-12-22):
- GET /me/calendar/calendarView?startDateTime&endDateTime            Calendars.ReadBasic
- GET /me/onlineMeetings?$filter=JoinWebUrl eq '<url>'               OnlineMeetings.Read
- GET /me/onlineMeetings/{id}/transcripts[/{tid}/content]            OnlineMeetingTranscript.Read.All
  (text/vtt; when the tenant disables speaker attribution Graph answers 403
  SpeakerAttributionNotAllowed and the unattributed text format is requested instead)
- GET /me/onlineMeetings/{id}/recordings[/{rid}/content]             OnlineMeetingRecording.Read.All
  (Graph only lets the meeting organizer download recordings with delegated permissions)
Microsoft documents no endpoint to revoke a delegated refresh token; disconnecting deletes the
tokens here and the person can remove the app's consent at myapps.microsoft.com.
"""

from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import quote, urlencode

from app.connectors import http
from app.connectors.base import (AppConfig, Capabilities, Fetched, MeetingConnector, RemoteArtifact, RemoteMeeting,
                                 TokenSet, token_call)

GRAPH = "https://graph.microsoft.com/v1.0"
LOGIN = "https://login.microsoftonline.com"
TENANT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,99}$")
UNATTRIBUTED = "application/vnd.microsoft.graph.transcript+text"


def _when(value: object) -> datetime | None:
    if isinstance(value, dict):
        value = value.get("dateTime")
    if not isinstance(value, str) or len(value) < 19:
        return None
    try:
        return datetime.fromisoformat(value[:19])
    except ValueError:
        return None


class TeamsConnector(MeetingConnector):
    key = "teams"
    name = "Microsoft Teams"
    hosts = ("graph.microsoft.com", "login.microsoftonline.com")
    capabilities = Capabilities(
        list_meetings=True, transcript=True, recording=True, participants=True, live=False,
        live_reason="Recibir audio en tiempo real exige un bot de medios alojado (Azure, Windows Server con "
                    "Real-time Media Platform) y su aprobación por el administrador de Microsoft 365. No está "
                    "implementado: se procesa la transcripción o la grabación oficial al terminar la reunión.")
    setup = {
        "portal": "Microsoft Entra ID › Registros de aplicaciones",
        "app_type": "Aplicación web (cliente confidencial) de un solo inquilino",
        "permissions": ["User.Read", "Calendars.ReadBasic", "OnlineMeetings.Read", "OnlineMeetingTranscript.Read.All",
                        "OnlineMeetingRecording.Read.All (solo si se importan grabaciones)", "offline_access"],
        "permission_type": "Delegados. Requieren consentimiento del administrador del inquilino.",
        "notes": ["La transcripción debe estar activada en la reunión de Teams.",
                  "El administrador puede desactivar el acceso por Graph a transcripciones; entonces la plataforma "
                  "responde con un error de permiso.",
                  "Solo quien organizó la reunión puede descargar la grabación con permisos delegados."],
    }

    def scopes(self, cfg: AppConfig) -> list[str]:
        base = ["offline_access", "User.Read", "Calendars.ReadBasic", "OnlineMeetings.Read",
                "OnlineMeetingTranscript.Read.All"]
        return base + (["OnlineMeetingRecording.Read.All"] if cfg.import_recordings else [])

    def _tenant(self, cfg: AppConfig) -> str:
        if not cfg.tenant or not TENANT.match(cfg.tenant):
            raise http.ConnectorError(409, "connector_not_configured", "Falta el inquilino de Microsoft 365.")
        return cfg.tenant

    def authorize_url(self, cfg: AppConfig, *, state: str, challenge: str, redirect_uri: str) -> str:
        q = {"client_id": cfg.client_id, "response_type": "code", "redirect_uri": redirect_uri,
             "response_mode": "query", "scope": " ".join(self.scopes(cfg)), "state": state,
             "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"}
        return f"{LOGIN}/{self._tenant(cfg)}/oauth2/v2.0/authorize?{urlencode(q)}"

    def _token(self, cfg: AppConfig, data: dict[str, str], refreshing: bool) -> TokenSet:
        data = {"client_id": cfg.client_id, "client_secret": cfg.client_secret,
                "scope": " ".join(self.scopes(cfg)), **data}
        return token_call(f"{LOGIN}/{self._tenant(cfg)}/oauth2/v2.0/token", self.hosts, data, refreshing=refreshing)

    def exchange_code(self, cfg: AppConfig, *, code: str, verifier: str, redirect_uri: str) -> TokenSet:
        return self._token(cfg, {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
                                 "code_verifier": verifier}, False)

    def refresh(self, cfg: AppConfig, refresh_token: str) -> TokenSet:
        return self._token(cfg, {"grant_type": "refresh_token", "refresh_token": refresh_token}, True)

    def _get(self, token: str, path_or_url: str, *, params: dict[str, str] | None = None,
             headers: dict[str, str] | None = None, max_bytes: int = http.MAX_JSON, what: str) -> http.Response:
        url = path_or_url if path_or_url.startswith("https://") else GRAPH + path_or_url
        resp = http.request("GET", url, hosts=self.hosts, token=token, params=params, headers=headers,
                            max_bytes=max_bytes, what=what)
        http.raise_for(resp, what)
        return resp

    def account(self, token: str) -> str:
        me = self._get(token, "/me", params={"$select": "displayName,userPrincipalName"}, what="me").json()
        return str(me.get("userPrincipalName") or me.get("displayName") or "Cuenta de Microsoft")[:200]

    def list_meetings(self, token: str, start: datetime, end: datetime) -> list[RemoteMeeting]:
        params: dict[str, str] | None = {
            "startDateTime": start.strftime("%Y-%m-%dT%H:%M:%S"), "endDateTime": end.strftime("%Y-%m-%dT%H:%M:%S"),
            "$select": "subject,start,end,isOnlineMeeting,onlineMeeting,onlineMeetingProvider",
            "$top": "100"}
        url = "/me/calendar/calendarView"
        out: list[RemoteMeeting] = []
        for _ in range(5):
            body = self._get(token, url, params=params, headers={"Prefer": 'outlook.timezone="UTC"'},
                             what="calendar").json()
            for ev in body.get("value") or []:
                join = (ev.get("onlineMeeting") or {}).get("joinUrl") if isinstance(ev, dict) else None
                if not ev.get("isOnlineMeeting") or ev.get("onlineMeetingProvider") != "teamsForBusiness" or not join:
                    continue
                out.append(RemoteMeeting(ref=str(join), title=str(ev.get("subject") or "Reunión de Teams")[:200],
                                         start=_when(ev.get("start")), end=_when(ev.get("end"))))
            nxt = body.get("@odata.nextLink")
            if not isinstance(nxt, str) or len(out) >= 300:
                break
            url, params = nxt, None
        return out

    def _meeting_id(self, token: str, join_url: str) -> str:
        if not join_url.startswith("https://") or len(join_url) > 2000:
            raise http.ConnectorError(400, "invalid_reference", "Referencia de reunión no válida.")
        flt = "JoinWebUrl eq '" + join_url.replace("'", "''") + "'"
        items = self._get(token, "/me/onlineMeetings", params={"$filter": flt}, what="meeting").json().get("value")
        if not items or not isinstance(items[0], dict) or not items[0].get("id"):
            raise http.ConnectorError(404, "platform_not_found",
                                      "Teams no encontró la reunión en línea asociada a este evento.")
        return quote(str(items[0]["id"]), safe="")

    def list_artifacts(self, token: str, ref: str, recordings: bool) -> list[RemoteArtifact]:
        mid = self._meeting_id(token, ref)
        out: list[RemoteArtifact] = []
        for t in self._get(token, f"/me/onlineMeetings/{mid}/transcripts", what="transcripts").json().get("value") or []:
            if isinstance(t, dict) and t.get("id"):
                created = str(t.get("createdDateTime") or "")[:16].replace("T", " ")
                out.append(RemoteArtifact(id=str(t["id"]), kind="transcripcion",
                                          label=f"Transcripción de Teams {created}".strip(), format="vtt"))
        if recordings:
            for r in self._get(token, f"/me/onlineMeetings/{mid}/recordings", what="recordings").json().get("value") or []:
                if isinstance(r, dict) and r.get("id"):
                    created = str(r.get("createdDateTime") or "")[:16].replace("T", " ")
                    out.append(RemoteArtifact(id=str(r["id"]), kind="grabacion",
                                              label=f"Grabación de Teams {created}".strip(), format="mp4"))
        return out

    def fetch(self, cfg: AppConfig, token: str, ref: str, artifact_id: str, kind: str, max_bytes: int) -> Fetched:
        mid = self._meeting_id(token, ref)
        aid = quote(artifact_id, safe="")
        if kind == "grabacion":
            resp = self._get(token, f"/me/onlineMeetings/{mid}/recordings/{aid}/content", headers={"Accept": "*/*"},
                             max_bytes=max_bytes, what="recording_content")
            return Fetched("teams-grabacion.mp4", resp.content)
        path = f"/me/onlineMeetings/{mid}/transcripts/{aid}/content"
        try:
            resp = self._get(token, path, params={"$format": "text/vtt"}, headers={"Accept": "text/vtt"},
                             max_bytes=max_bytes, what="transcript_content")
        except http.ConnectorError as exc:
            if exc.platform_code != "SpeakerAttributionNotAllowed":
                raise
            resp = self._get(token, path, headers={"Accept": UNATTRIBUTED}, max_bytes=max_bytes,
                             what="transcript_content_unattributed")
        is_vtt = resp.content.lstrip(b"\xef\xbb\xbf \r\n").startswith(b"WEBVTT")
        return Fetched("teams-transcripcion.vtt" if is_vtt else "teams-transcripcion.txt", resp.content)
