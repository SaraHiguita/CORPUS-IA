"""MeetingConnector: the provider-neutral contract every platform adapter implements.

The rest of the system (service, routes, interface) only knows this contract, so a platform can be
added or replaced without touching the meeting pipeline. An adapter declares honestly what its
platform allows through official APIs with delegated permissions; anything it does not declare
is not offered to users.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Capabilities:
    list_meetings: bool          # identify the user's meetings and read their metadata
    transcript: bool             # download the platform's own transcript
    recording: bool              # download the platform's recording (audio or video)
    participants: bool           # speaker names come from the platform's records
    live: bool                   # join as a visible participant / receive media during the meeting
    live_reason: str             # why live processing is not offered (shown to administrators)
    recording_reason: str = ""   # why recordings are not offered, when they are not


@dataclass
class AppConfig:
    """The organization's OAuth application, decrypted only for the duration of a call."""
    client_id: str
    client_secret: str
    tenant: str | None
    import_recordings: bool


@dataclass
class TokenSet:
    access_token: str
    refresh_token: str | None
    expires_in: int | None
    scope: str | None


@dataclass
class RemoteArtifact:
    id: str
    kind: str            # "transcripcion" | "grabacion"
    label: str
    format: str          # vtt, txt, m4a, mp4...
    ready: bool = True
    size_bytes: int | None = None


@dataclass
class RemoteMeeting:
    ref: str                       # opaque reference the adapter understands (never trusted for access)
    title: str
    start: datetime | None
    end: datetime | None
    artifacts: list[RemoteArtifact] | None = None   # None: ask for them with list_artifacts
    extra: dict = field(default_factory=dict)


@dataclass
class Fetched:
    filename: str
    data: bytes


def token_call(url: str, hosts: tuple[str, ...], data: dict[str, str], *, refreshing: bool,
               auth: tuple[str, str] | None = None) -> TokenSet:
    """POST to a token endpoint. A refused refresh means the person must connect again."""
    from app.connectors import http

    resp = http.request("POST", url, hosts=hosts, data=data, auth=auth, what="token")
    if resp.status in (400, 401):
        code = http.platform_code(resp)
        if refreshing:
            raise http.reconnect()
        raise http.ConnectorError(400, "oauth_failed", "La plataforma no aceptó la autorización. Inténtelo de nuevo; "
                                                       "si persiste, revise la configuración de la aplicación.", code)
    http.raise_for(resp, "token")
    body = resp.json()
    access = body.get("access_token")
    if not isinstance(access, str) or not access:
        raise http.ConnectorError(502, "platform_bad_response", "La plataforma no devolvió un token de acceso.")
    expires = body.get("expires_in")
    refresh = body.get("refresh_token")
    scope = body.get("scope")
    return TokenSet(access_token=access, refresh_token=refresh if isinstance(refresh, str) and refresh else None,
                    expires_in=int(expires) if isinstance(expires, (int, str)) and str(expires).isdigit() else None,
                    scope=scope[:1000] if isinstance(scope, str) else None)


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode()
    return verifier, challenge


class MeetingConnector(ABC):
    key: str
    name: str
    hosts: tuple[str, ...]
    capabilities: Capabilities
    # Shown to administrators: what to register in the platform and which permissions to grant.
    setup: dict

    @abstractmethod
    def scopes(self, cfg: AppConfig) -> list[str]: ...

    @abstractmethod
    def authorize_url(self, cfg: AppConfig, *, state: str, challenge: str, redirect_uri: str) -> str: ...

    @abstractmethod
    def exchange_code(self, cfg: AppConfig, *, code: str, verifier: str, redirect_uri: str) -> TokenSet: ...

    @abstractmethod
    def refresh(self, cfg: AppConfig, refresh_token: str) -> TokenSet: ...

    def revoke(self, cfg: AppConfig, token: str) -> bool:
        """Revokes the grant at the platform when it offers an endpoint for it. False: not offered."""
        return False

    @abstractmethod
    def account(self, token: str) -> str:
        """A label for the connected account (email or name), shown to its owner only."""

    @abstractmethod
    def list_meetings(self, token: str, start: datetime, end: datetime) -> list[RemoteMeeting]: ...

    @abstractmethod
    def list_artifacts(self, token: str, ref: str, recordings: bool) -> list[RemoteArtifact]: ...

    @abstractmethod
    def fetch(self, cfg: AppConfig, token: str, ref: str, artifact_id: str, kind: str, max_bytes: int) -> Fetched: ...
