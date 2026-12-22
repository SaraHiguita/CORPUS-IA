"""Google Meet through the Meet REST API v2 (user authentication, Google Workspace accounts).

Official endpoints used (developers.google.com/meet, read 2026-12-22):
- GET /v2/conferenceRecords?filter=start_time>=... AND start_time<=...      meetings.space.readonly
- GET /v2/{conferenceRecord}/transcripts                                  (state FILE_GENERATED / ENDED)
- GET /v2/{conferenceRecord}/transcripts/{t}/entries   (participant, text, startTime, endTime; ≤100/page)
- GET /v2/{conferenceRecord}/participants              (signedinUser / anonymousUser / phoneUser displayName)
The owner or a participant of the meeting space can read these artifacts; Google deletes them
30 days after the conference ends. Recordings live in the organizer's Google Drive and need the
restricted scope drive.readonly (Google security assessment): not requested, so recordings are not
offered for Meet. The transcript entries are turned into WebVTT here, keeping the platform's
timestamps and speaker names; nothing is added.
"""

from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlencode

from app.connectors import http
from app.connectors.base import (AppConfig, Capabilities, Fetched, MeetingConnector, RemoteArtifact, RemoteMeeting,
                                 TokenSet, token_call)
from app.meetings.transcripts import MAX_SEGMENTS

API = "https://meet.googleapis.com/v2"
OAUTH_EXCHANGE_URL = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
SCOPE = "https://www.googleapis.com/auth/meetings.space.readonly"
RECORD = re.compile(r"^conferenceRecords/[A-Za-z0-9_\-]{1,200}$")
TRANSCRIPT_ID = re.compile(r"^[A-Za-z0-9_\-]{1,200}$")


def _ts(value: object) -> datetime | None:
    if not isinstance(value, str) or len(value) < 19:
        return None
    try:  # RFC 3339 with nanoseconds: keep microseconds, convert to naive UTC
        head, _, frac = value.rstrip("Z").partition(".")
        frac = "".join(ch for ch in frac if ch.isdigit())[:6]
        parsed = datetime.fromisoformat(head[:19] + (f".{frac.ljust(6, '0')}" if frac else ""))
        return parsed
    except ValueError:
        return None


def _vtt_time(ms: int) -> str:
    h, rem = divmod(max(ms, 0), 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def _safe(text: str, limit: int) -> str:
    # WebVTT has no escaping we rely on: keep the cue and voice syntax out of spoken text.
    text = " ".join(text.split()).replace("-->", "->").replace("<", "‹").replace(">", "›")
    return text[:limit]


class MeetConnector(MeetingConnector):
    key = "meet"
    name = "Google Meet"
    hosts = ("meet.googleapis.com", "oauth2.googleapis.com", "openidconnect.googleapis.com")
    capabilities = Capabilities(
        list_meetings=True, transcript=True, recording=False, participants=True, live=False,
        live_reason="La API de medios de Meet en tiempo real está en programa de vista previa para desarrolladores "
                    "y exige inscripción de la organización. No está implementado: se procesa la transcripción "
                    "oficial al terminar la reunión.",
        recording_reason="Las grabaciones se guardan en Google Drive y su descarga exige el permiso restringido "
                         "drive.readonly (evaluación de seguridad de Google). Puede descargarlas de Drive y usar "
                         "«Importar grabación».")
    setup = {
        "portal": "Google Cloud Console › APIs y servicios",
        "app_type": "Cliente OAuth de tipo “Aplicación web” con la API de Google Meet REST habilitada; "
                    "pantalla de consentimiento de tipo interno (solo su Workspace)",
        "permissions": ["openid", "email", SCOPE],
        "permission_type": "Autenticación de usuario. meetings.space.readonly es un permiso sensible.",
        "notes": ["Disponible para cuentas de Google Workspace; la transcripción debe activarse en la reunión.",
                  "Google elimina los registros de la conferencia 30 días después de que termina."],
    }

    def scopes(self, cfg: AppConfig) -> list[str]:
        return ["openid", "email", SCOPE]

    def authorize_url(self, cfg: AppConfig, *, state: str, challenge: str, redirect_uri: str) -> str:
        q = {"client_id": cfg.client_id, "redirect_uri": redirect_uri, "response_type": "code",
             "scope": " ".join(self.scopes(cfg)), "state": state, "code_challenge": challenge,
             "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"}
        return f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(q)}"

    def exchange_code(self, cfg: AppConfig, *, code: str, verifier: str, redirect_uri: str) -> TokenSet:
        return token_call(OAUTH_EXCHANGE_URL, self.hosts, {"client_id": cfg.client_id, "client_secret": cfg.client_secret,
                                              "grant_type": "authorization_code", "code": code,
                                              "redirect_uri": redirect_uri, "code_verifier": verifier},
                          refreshing=False)

    def refresh(self, cfg: AppConfig, refresh_token: str) -> TokenSet:
        return token_call(OAUTH_EXCHANGE_URL, self.hosts, {"client_id": cfg.client_id, "client_secret": cfg.client_secret,
                                              "grant_type": "refresh_token", "refresh_token": refresh_token},
                          refreshing=True)

    def revoke(self, cfg: AppConfig, token: str) -> bool:
        resp = http.request("POST", REVOKE, hosts=self.hosts, data={"token": token}, what="revoke")
        return resp.status < 400

    def _get(self, token: str, url: str, params: dict[str, str] | None, what: str) -> dict:
        resp = http.request("GET", url, hosts=self.hosts, token=token, params=params, what=what)
        http.raise_for(resp, what)
        return resp.json()

    def account(self, token: str) -> str:
        return str(self._get(token, USERINFO, None, "userinfo").get("email") or "Cuenta de Google")[:200]

    def list_meetings(self, token: str, start: datetime, end: datetime) -> list[RemoteMeeting]:
        flt = (f'start_time>="{start.strftime("%Y-%m-%dT%H:%M:%SZ")}" AND '
               f'start_time<="{end.strftime("%Y-%m-%dT%H:%M:%SZ")}"')
        params = {"filter": flt, "pageSize": "100"}
        out: list[RemoteMeeting] = []
        for _ in range(3):
            body = self._get(token, f"{API}/conferenceRecords", params, "conference_records")
            for rec in body.get("conferenceRecords") or []:
                name = rec.get("name") if isinstance(rec, dict) else None
                if isinstance(name, str) and RECORD.match(name):
                    out.append(RemoteMeeting(ref=name, title="Reunión de Google Meet", start=_ts(rec.get("startTime")),
                                             end=_ts(rec.get("endTime"))))
            token_next = body.get("nextPageToken")
            if not isinstance(token_next, str) or not token_next:
                break
            params = {**params, "pageToken": token_next}
        return out

    def _record(self, ref: str) -> str:
        if not RECORD.match(ref):
            raise http.ConnectorError(400, "invalid_reference", "Referencia de reunión no válida.")
        return ref

    def list_artifacts(self, token: str, ref: str, recordings: bool) -> list[RemoteArtifact]:
        body = self._get(token, f"{API}/{self._record(ref)}/transcripts", None, "transcripts")
        out = []
        for t in body.get("transcripts") or []:
            name = t.get("name") if isinstance(t, dict) else None
            tid = name.rsplit("/", 1)[-1] if isinstance(name, str) else ""
            if TRANSCRIPT_ID.match(tid):
                state = t.get("state")
                out.append(RemoteArtifact(id=tid, kind="transcripcion", label="Transcripción de Google Meet",
                                          format="vtt", ready=state in ("ENDED", "FILE_GENERATED")))
        return out

    def _names(self, token: str, ref: str) -> dict[str, str]:
        names: dict[str, str] = {}
        params = {"pageSize": "250"}
        for _ in range(10):
            body = self._get(token, f"{API}/{ref}/participants", params, "participants")
            for p in body.get("participants") or []:
                if not isinstance(p, dict) or not isinstance(p.get("name"), str):
                    continue
                who = p.get("signedinUser") or p.get("anonymousUser") or p.get("phoneUser") or {}
                label = who.get("displayName") if isinstance(who, dict) else None
                if isinstance(label, str) and label.strip():
                    names[p["name"]] = label
            nxt = body.get("nextPageToken")
            if not isinstance(nxt, str) or not nxt:
                break
            params = {"pageSize": "250", "pageToken": nxt}
        return names

    def fetch(self, cfg: AppConfig, token: str, ref: str, artifact_id: str, kind: str, max_bytes: int) -> Fetched:
        if kind != "transcripcion":
            raise http.ConnectorError(400, "unsupported_artifact", self.capabilities.recording_reason)
        ref = self._record(ref)
        if not TRANSCRIPT_ID.match(artifact_id):
            raise http.ConnectorError(400, "invalid_reference", "Referencia de transcripción no válida.")
        entries: list[dict] = []
        params = {"pageSize": "100"}
        while len(entries) < MAX_SEGMENTS:
            body = self._get(token, f"{API}/{ref}/transcripts/{artifact_id}/entries", params, "transcript_entries")
            entries += [e for e in body.get("transcriptEntries") or [] if isinstance(e, dict)]
            nxt = body.get("nextPageToken")
            if not isinstance(nxt, str) or not nxt:
                break
            params = {"pageSize": "100", "pageToken": nxt}
        if not entries:
            raise http.ConnectorError(409, "platform_empty", "La transcripción de Google Meet no tiene contenido.")
        names = self._names(token, ref)
        starts = [t for t in (_ts(e.get("startTime")) for e in entries) if t]
        origin = min(starts) if starts else None
        lines = ["WEBVTT", ""]
        size = 8
        for e in entries[:MAX_SEGMENTS]:
            st, en = _ts(e.get("startTime")), _ts(e.get("endTime"))
            text = _safe(str(e.get("text") or ""), 4000)
            if not text or st is None or origin is None:
                continue
            a = int((st - origin).total_seconds() * 1000)
            b = int(((en or st) - origin).total_seconds() * 1000)
            who = _safe(names.get(str(e.get("participant") or ""), ""), 80)
            cue = f"{_vtt_time(a)} --> {_vtt_time(max(a, b))}\n" + (f"<v {who}>{text}" if who else text) + "\n"
            size += len(cue.encode("utf-8")) + 1
            if size > max_bytes:
                raise http.ConnectorError(413, "platform_file_too_large", "La transcripción supera el tamaño permitido.")
            lines.append(cue)
        return Fetched("meet-transcripcion.vtt", "\n".join(lines).encode("utf-8"))
