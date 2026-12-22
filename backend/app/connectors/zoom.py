"""Zoom through its REST API v2 with a user-managed OAuth app (the signed-in person).

Official endpoints used (developers.zoom.us, read 2026-12-22):
- authorize https://zoom.us/oauth/authorize, token and refresh POST https://zoom.us/oauth/token
  (client id and secret as HTTP Basic), revoke POST https://zoom.us/oauth/revoke; refresh tokens
  rotate and expire after 90 days, access tokens after one hour.
- GET /v2/users/me/recordings?from&to (cloud recordings, at most one month per request)
- GET /v2/meetings/{uuid}/recordings (files of one meeting: TRANSCRIPT .vtt, M4A audio_only...)
The file list is fetched again before each download and the download URL must be a zoom.us host:
a URL sent by a browser is never followed. Only cloud recordings exist in the API; local
recordings stay on the computer that made them (use «Importar grabación»).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from urllib.parse import quote, urlencode

from app.connectors import http
from app.connectors.base import (AppConfig, Capabilities, Fetched, MeetingConnector, RemoteArtifact, RemoteMeeting,
                                 TokenSet, token_call)

API = "https://api.zoom.us/v2"
OAUTH = "https://zoom.us/oauth"


def _ts(value: object) -> datetime | None:
    if not isinstance(value, str) or len(value) < 19:
        return None
    try:
        return datetime.fromisoformat(value[:19])
    except ValueError:
        return None


def _artifact(f: dict) -> RemoteArtifact | None:
    ftype = str(f.get("file_type") or "").upper()
    fid = f.get("id")
    if not isinstance(fid, str) or not fid:
        return None
    ready = str(f.get("status") or "completed").lower() == "completed"
    size = f.get("file_size") if isinstance(f.get("file_size"), int) else None
    if ftype == "TRANSCRIPT":
        return RemoteArtifact(id=fid, kind="transcripcion", label="Transcripción de audio de Zoom", format="vtt",
                              ready=ready, size_bytes=size)
    if ftype == "M4A":
        return RemoteArtifact(id=fid, kind="grabacion", label="Grabación de solo audio de Zoom", format="m4a",
                              ready=ready, size_bytes=size)
    return None


class ZoomConnector(MeetingConnector):
    key = "zoom"
    name = "Zoom"
    hosts = ("zoom.us", "api.zoom.us", ".zoom.us")
    capabilities = Capabilities(
        list_meetings=True, transcript=True, recording=True, participants=True, live=False,
        live_reason="Recibir audio durante la reunión exige una aplicación con el Meeting SDK o RTMS, revisada "
                    "por Zoom y aprobada por el anfitrión en cada reunión. No está implementado: se procesa la "
                    "grabación o la transcripción en la nube al terminar.")
    setup = {
        "portal": "Zoom App Marketplace › Develop › Build App",
        "app_type": "Aplicación General con OAuth, autorizada por el usuario (user-managed)",
        "permissions": ["Lectura de las grabaciones en la nube del usuario (recording:read o sus ámbitos granulares "
                        "cloud_recording:read:list_user_recordings y cloud_recording:read:list_recording_files)",
                        "Lectura del perfil del usuario (user:read o user:read:user)"],
        "permission_type": "Ámbitos configurados en la aplicación de Zoom; Zoom los muestra al usuario al autorizar.",
        "notes": ["Requiere grabación en la nube (planes de pago) y, para la transcripción, la opción "
                  "“Transcripción de audio” activada en la cuenta.",
                  "Zoom puede exigir que la dirección de retorno use HTTPS fuera de localhost."],
    }

    def scopes(self, cfg: AppConfig) -> list[str]:
        return []   # Zoom takes the scopes configured in the app, not from the authorize request

    def _basic(self, cfg: AppConfig) -> tuple[str, str]:
        return cfg.client_id, cfg.client_secret

    def authorize_url(self, cfg: AppConfig, *, state: str, challenge: str, redirect_uri: str) -> str:
        q = {"response_type": "code", "client_id": cfg.client_id, "redirect_uri": redirect_uri, "state": state,
             "code_challenge": challenge, "code_challenge_method": "S256"}
        return f"{OAUTH}/authorize?{urlencode(q)}"

    def exchange_code(self, cfg: AppConfig, *, code: str, verifier: str, redirect_uri: str) -> TokenSet:
        return token_call(f"{OAUTH}/token", self.hosts, {"grant_type": "authorization_code", "code": code,
                                                         "redirect_uri": redirect_uri, "code_verifier": verifier},
                          refreshing=False, auth=self._basic(cfg))

    def refresh(self, cfg: AppConfig, refresh_token: str) -> TokenSet:
        return token_call(f"{OAUTH}/token", self.hosts, {"grant_type": "refresh_token", "refresh_token": refresh_token},
                          refreshing=True, auth=self._basic(cfg))

    def revoke(self, cfg: AppConfig, token: str) -> bool:
        resp = http.request("POST", f"{OAUTH}/revoke", hosts=self.hosts, data={"token": token},
                            auth=self._basic(cfg), what="revoke")
        return resp.status < 400

    def _get(self, token: str, url: str, params: dict[str, str] | None, what: str) -> dict:
        resp = http.request("GET", url, hosts=self.hosts, token=token, params=params, what=what)
        http.raise_for(resp, what)
        return resp.json()

    def account(self, token: str) -> str:
        me = self._get(token, f"{API}/users/me", None, "me")
        name = " ".join(str(me.get(k) or "") for k in ("first_name", "last_name")).strip()
        return str(me.get("email") or name or "Cuenta de Zoom")[:200]

    def list_meetings(self, token: str, start: datetime, end: datetime) -> list[RemoteMeeting]:
        out: list[RemoteMeeting] = []
        cursor = start
        while cursor < end and len(out) < 300:
            until = min(cursor + timedelta(days=29), end)
            params = {"from": cursor.strftime("%Y-%m-%d"), "to": until.strftime("%Y-%m-%d"), "page_size": "100"}
            for _ in range(5):
                body = self._get(token, f"{API}/users/me/recordings", params, "recordings")
                for mt in body.get("meetings") or []:
                    if not isinstance(mt, dict) or not isinstance(mt.get("uuid"), str):
                        continue
                    arts = [a for a in (_artifact(f) for f in mt.get("recording_files") or [] if isinstance(f, dict))
                            if a]
                    begin = _ts(mt.get("start_time"))
                    dur = mt.get("duration") if isinstance(mt.get("duration"), int) else None
                    out.append(RemoteMeeting(ref=mt["uuid"], title=str(mt.get("topic") or "Reunión de Zoom")[:200],
                                             start=begin, end=begin + timedelta(minutes=dur) if begin and dur else None,
                                             artifacts=arts))
                nxt = body.get("next_page_token")
                if not isinstance(nxt, str) or not nxt:
                    break
                params = {**params, "next_page_token": nxt}
            cursor = until + timedelta(days=1)
        seen: set[str] = set()
        return [m for m in out if not (m.ref in seen or seen.add(m.ref))]

    def _files(self, token: str, ref: str) -> list[dict]:
        if not ref or len(ref) > 200:
            raise http.ConnectorError(400, "invalid_reference", "Referencia de reunión no válida.")
        # Zoom: a UUID that starts with "/" or contains "//" must be encoded twice.
        uuid = quote(quote(ref, safe=""), safe="") if ref.startswith("/") or "//" in ref else quote(ref, safe="")
        body = self._get(token, f"{API}/meetings/{uuid}/recordings", None, "meeting_recordings")
        return [f for f in body.get("recording_files") or [] if isinstance(f, dict)]

    def list_artifacts(self, token: str, ref: str, recordings: bool) -> list[RemoteArtifact]:
        return [a for a in (_artifact(f) for f in self._files(token, ref)) if a]

    def fetch(self, cfg: AppConfig, token: str, ref: str, artifact_id: str, kind: str, max_bytes: int) -> Fetched:
        match = next((f for f in self._files(token, ref) if f.get("id") == artifact_id), None)
        art = _artifact(match) if match else None
        if art is None or art.kind != kind:
            raise http.ConnectorError(404, "platform_not_found", "Zoom no encontró ese archivo de la reunión.")
        if not art.ready:
            raise http.ConnectorError(409, "platform_not_ready", "Zoom todavía está procesando este archivo.")
        url = match.get("download_url")
        if not isinstance(url, str):
            raise http.ConnectorError(502, "platform_bad_response", "Zoom no indicó cómo descargar el archivo.")
        resp = http.request("GET", url, hosts=self.hosts, token=token, headers={"Accept": "*/*"},
                            max_bytes=max_bytes, what="download")
        http.raise_for(resp, "download")
        return Fetched(f"zoom-{'transcripcion.vtt' if kind == 'transcripcion' else 'grabacion.m4a'}", resp.content)
