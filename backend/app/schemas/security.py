from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Category = Literal["acceso_no_autorizado", "credenciales_comprometidas", "fuga_de_datos", "abuso_de_ia",
                   "integracion", "disponibilidad", "codigo_malicioso", "otro"]
Severity = Literal["low", "medium", "high", "critical"]
Status = Literal["detectado", "clasificado", "contenido", "en_investigacion", "recuperado", "cerrado"]
NoteKind = Literal["nota", "evidencia"]


class IncidentCreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(None, max_length=8000)
    category: Category
    severity: Severity
    personal_data: bool = False
    related_events: list[int] = Field(default_factory=list, max_length=50)
    detected_at: datetime | None = None


class IncidentUpdateIn(BaseModel):
    category: Category | None = None
    severity: Severity | None = None
    personal_data: bool | None = None
    owner_membership_id: str | None = Field(None, max_length=36)
    root_cause: str | None = Field(None, max_length=8000)
    corrective: str | None = Field(None, max_length=8000)
    verification: str | None = Field(None, max_length=8000)
    notification_required: bool | None = None
    notified: bool | None = None
    notification_note: str | None = Field(None, max_length=8000)


class StatusIn(BaseModel):
    status: Status
    note: str | None = Field(None, max_length=8000)


class NoteIn(BaseModel):
    kind: NoteKind = "nota"
    text: str = Field(min_length=1, max_length=8000)


class ContainmentIn(BaseModel):
    action: Literal["revoke_sessions", "suspend_member", "revoke_integrations"]
    membership_id: str = Field(min_length=1, max_length=36)
    note: str | None = Field(None, max_length=8000)


class IncidentSummaryOut(BaseModel):
    id: str
    number: int
    title: str
    category: str
    severity: str
    status: str
    personal_data: bool
    detected_at: datetime
    contained_at: datetime | None
    closed_at: datetime | None
    updated_at: datetime
    owner_name: str | None


class EntryOut(BaseModel):
    id: int
    created_at: datetime
    kind: str
    author_name: str | None
    text: str | None
    details: dict | None


class IncidentOut(IncidentSummaryOut):
    description: str | None
    recovered_at: datetime | None
    notification_required: bool | None
    notified_at: datetime | None
    root_cause: str | None
    corrective: str | None
    verification: str | None
    verified_at: datetime | None
    related_events: list[int]
    missing_to_close: list[str]
    entries: list[EntryOut]


class ActiveSessionOut(BaseModel):
    id: str
    membership_id: str | None
    user_name: str
    email: str
    created_at: datetime
    last_seen_at: datetime
    ip_address: str | None
    user_agent: str | None
    mfa_verified: bool


class DetectionOut(BaseModel):
    raised: int


class PrivacyRequestIn(BaseModel):
    kind: Literal["consulta", "correccion", "eliminacion", "revocacion", "otro"]
    detail: str = Field(min_length=1, max_length=4000)


class PrivacyResolveIn(BaseModel):
    status: Literal["en_tramite", "resuelta", "rechazada"]
    response: str | None = Field(None, max_length=4000)


class PrivacyRequestOut(BaseModel):
    id: str
    kind: str
    status: str
    detail: str
    response: str | None
    created_at: datetime
    due_at: datetime
    resolved_at: datetime | None
    overdue: bool
    requester_name: str | None = None
    requester_email: str | None = None
