from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import StrictModel
from app.schemas.meetings import Classification, Scope

Provider = Literal["teams", "meet", "zoom"]


class CapabilitiesOut(BaseModel):
    list_meetings: bool
    transcript: bool
    recording: bool
    participants: bool
    live: bool
    live_reason: str
    recording_reason: str


class ConnectionOut(BaseModel):
    status: str
    account: str | None
    connected_at: datetime
    last_used_at: datetime | None
    last_error_code: str | None


class ConnectorOut(BaseModel):
    provider: Provider
    name: str
    available: bool                 # enabled and configured by the organization
    import_recordings: bool
    capabilities: CapabilitiesOut
    connection: ConnectionOut | None
    verified: bool                  # a real call to the platform has succeeded in this organization


class SetupOut(BaseModel):
    portal: str
    app_type: str
    permissions: list[str]
    permission_type: str
    notes: list[str]


class AdminConnectorOut(BaseModel):
    provider: Provider
    name: str
    enabled: bool
    configured: bool
    client_id: str | None
    has_secret: bool
    tenant: str | None
    import_recordings: bool
    redirect_uri: str
    capabilities: CapabilitiesOut
    setup: SetupOut
    active_connections: int
    last_check_at: datetime | None
    last_check_ok: bool | None
    last_error_code: str | None
    last_success_at: datetime | None
    updated_at: datetime | None


class AdminConnectorIn(StrictModel):
    enabled: bool | None = None
    client_id: str | None = Field(default=None, max_length=200)
    client_secret: str | None = Field(default=None, max_length=500)
    clear_secret: bool = False
    tenant: str | None = Field(default=None, max_length=100)
    import_recordings: bool | None = None


class CheckOut(BaseModel):
    account: str
    meetings: int


class AuthorizeOut(BaseModel):
    url: str


class CompleteIn(StrictModel):
    state: str = Field(min_length=20, max_length=200)
    code: str | None = Field(default=None, max_length=4000)
    error: str | None = Field(default=None, max_length=200)


class CompleteOut(BaseModel):
    provider: Provider
    account: str | None


class ArtifactOut(BaseModel):
    id: str
    kind: Literal["transcripcion", "grabacion"]
    label: str
    format: str
    ready: bool
    size_bytes: int | None


class RemoteMeetingOut(BaseModel):
    ref: str
    title: str
    start: datetime | None
    end: datetime | None
    artifacts: list[ArtifactOut] | None


class ImportIn(StrictModel):
    ref: str = Field(min_length=1, max_length=2000)
    artifact_id: str = Field(min_length=1, max_length=500)
    kind: Literal["transcripcion", "grabacion"]
    title: str = Field(min_length=1, max_length=200)
    scheduled_at: datetime | None = None
    classification: Classification = "confidencial"
    language: Literal["es", "en", "pt", "fr"] = "es"
    scopes: list[Scope] = Field(min_length=1, max_length=3)
    method: Literal["verbal", "escrito", "aviso_plataforma", "otro"]
    note: str | None = Field(default=None, max_length=1000)
    confirm: Literal[True]
    analyze: bool = False


class ImportOut(BaseModel):
    meeting_id: str
    warning: str | None = None
