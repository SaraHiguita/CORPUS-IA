from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import OutModel, StrictModel

Classification = Literal["publico", "interno", "confidencial", "restringido"]
Modality = Literal["presencial", "virtual", "grabacion", "transcripcion"]
Platform = Literal["teams", "meet", "zoom", "otra"]
ItemKind = Literal["tema", "decision", "compromiso", "riesgo", "pregunta"]
DecisionState = Literal["acordada", "propuesta", "pendiente"]
ItemStatus = Literal["pendiente", "en_curso", "completado", "cancelado"]
Scope = Literal["grabacion", "transcripcion", "analisis_ia"]
Template = Literal["minuta", "ejecutivo", "detallado", "acta", "compromisos", "decisiones", "riesgos", "direccion",
                   "departamento"]


class MeetingIn(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    modality: Modality
    platform: Platform | None = None
    series: str | None = Field(default=None, max_length=120)
    classification: Classification = "confidencial"
    language: Literal["es", "en", "pt", "fr"] = "es"
    scheduled_at: datetime | None = None


class MeetingUpdateIn(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    platform: Platform | None = None
    series: str | None = Field(default=None, max_length=120)
    classification: Classification | None = None
    language: Literal["es", "en", "pt", "fr"] | None = None
    scheduled_at: datetime | None = None


class JobOut(OutModel):
    id: str
    kind: str
    status: str
    progress: int
    error_code: str | None
    created_at: datetime
    finished_at: datetime | None


class MeetingOut(OutModel):
    id: str
    title: str
    series: str | None
    modality: str
    platform: str | None
    status: str
    classification: str
    language: str
    scheduled_at: datetime | None
    started_at: datetime | None
    ended_at: datetime | None
    duration_seconds: int | None
    capture_state: str
    ai_status: str
    ai_error: str | None
    owner_id: str
    owner_name: str | None
    role: str
    created_at: datetime


class SectionOut(OutModel):
    text: str
    source: str


class ParticipantOut(OutModel):
    id: int
    name: str
    speaker: str | None
    user_id: str | None
    source: str


class ConsentOut(OutModel):
    id: int
    scopes: list[str]
    method: str
    notice_version: str
    declared_by_name: str | None
    declared_at: datetime
    note: str | None


class FileOut(OutModel):
    id: str
    kind: str
    name: str
    file_type: str
    size_bytes: int
    duration_ms: int | None
    created_at: datetime
    purged_at: datetime | None
    purge_reason: str | None
    chunk_count: int = 0          # live capture: chunks received (the next one to send)


class AccessOut(OutModel):
    user_id: str
    full_name: str
    email: str
    role: str


class DocumentLinkOut(OutModel):
    id: str
    title: str


class MeetingDetail(MeetingOut):
    sections: dict[str, SectionOut]
    participants: list[ParticipantOut]
    consents: list[ConsentOut]
    consented_scopes: list[str]
    files: list[FileOut]
    jobs: list[JobOut]
    access: list[AccessOut]
    documents: list[DocumentLinkOut]
    segment_count: int
    transcript_purged_at: datetime | None
    keep_recordings: bool
    previous_meeting_id: str | None


class SegmentOut(OutModel):
    id: int
    seq: int
    start_ms: int
    end_ms: int
    speaker: str
    text: str
    original: str | None
    source: str
    edited: bool


class SegmentEditIn(StrictModel):
    text: str | None = Field(default=None, min_length=1, max_length=4000)
    speaker: str | None = Field(default=None, min_length=1, max_length=80)


class SpeakerRenameIn(StrictModel):
    old: str = Field(min_length=1, max_length=80)
    new: str = Field(min_length=1, max_length=80)


class ItemIn(StrictModel):
    kind: ItemKind
    text: str = Field(min_length=1, max_length=2000)
    detail: str | None = Field(default=None, max_length=4000)
    decision_state: DecisionState | None = None
    evidence: list[int] = Field(default_factory=list, max_length=20)
    responsible_user_id: str | None = Field(default=None, max_length=36)
    responsible_name: str | None = Field(default=None, max_length=120)
    due_date: date | None = None


class ItemUpdateIn(StrictModel):
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    detail: str | None = Field(default=None, max_length=4000)
    decision_state: DecisionState | None = None
    evidence: list[int] | None = Field(default=None, max_length=20)
    responsible_user_id: str | None = Field(default=None, max_length=36)
    responsible_name: str | None = Field(default=None, max_length=120)
    due_date: date | None = None
    status: ItemStatus | None = None


class ItemOut(OutModel):
    id: str
    kind: str
    text: str
    detail: str | None
    decision_state: str | None
    origin: str
    review: str
    evidence: list[int]
    evidence_quote: str | None
    evidence_start_ms: list[int]
    responsible_user_id: str | None
    responsible: str | None
    due_date: date | None
    status: str | None
    overdue: bool
    created_at: datetime


class ReviewIn(StrictModel):
    decision: Literal["confirm", "discard"]


class SectionsIn(StrictModel):
    objective: str | None = Field(default=None, max_length=20_000)
    summary: str | None = Field(default=None, max_length=20_000)
    development: str | None = Field(default=None, max_length=40_000)
    conclusions: str | None = Field(default=None, max_length=20_000)
    next_steps: str | None = Field(default=None, max_length=20_000)


class ConsentIn(StrictModel):
    scopes: list[Scope] = Field(min_length=1, max_length=3)
    method: Literal["verbal", "escrito", "aviso_plataforma", "otro"]
    note: str | None = Field(default=None, max_length=1000)
    confirm: Literal[True]


class ParticipantIn(StrictModel):
    name: str | None = Field(default=None, max_length=120)
    user_id: str | None = Field(default=None, max_length=36)
    speaker: str | None = Field(default=None, max_length=80)


class ShareIn(StrictModel):
    user_id: str = Field(max_length=36)
    role: Literal["editor", "viewer"]


class DocumentLinkIn(StrictModel):
    document_id: str = Field(max_length=36)


class CaptureIn(StrictModel):
    action: Literal["start", "pause", "stop"]


class ReportIn(StrictModel):
    template: Template


class ReportOut(OutModel):
    id: str
    template: str
    template_title: str
    created_by_name: str | None
    created_at: datetime
    meeting_id: str
    meeting_title: str | None = None


class AskIn(StrictModel):
    content: str = Field(min_length=1, max_length=4000)


class CommitmentOut(ItemOut):
    meeting_id: str
    meeting_title: str
    meeting_date: datetime
    can_edit: bool


class SearchHit(OutModel):
    meeting_id: str
    meeting_title: str
    date: datetime
    kind: str
    text: str
    review: str
    item_id: str


class CompareBlock(OutModel):
    repeated: list[str]
    new: list[str]
    not_repeated: list[str]


class CompareOut(OutModel):
    other_id: str | None
    other_title: str | None
    other_date: datetime | None
    topics: CompareBlock | None = None
    decisions: CompareBlock | None = None
    risks: CompareBlock | None = None
    open_commitments: list[dict] = []


class RecurringOut(OutModel):
    series: str
    text: str
    meetings: int
    open: int


class PanelOut(OutModel):
    upcoming: list[MeetingOut]
    recent: list[MeetingOut]
    processing: list[dict]
    to_confirm: int
    due_soon: list[CommitmentOut]
    reports: list[ReportOut]


class StatusOut(OutModel):
    stt_engine: str
    stt_model: str
    stt_installed: bool
    ai_enabled: bool
    ai_allowed_for_meetings: bool
    keep_recordings: bool
    max_duration_minutes: int
    notice_version: str


class PolicyIn(StrictModel):
    keep_recordings: bool | None = None
    recording_days: int | None = Field(default=None, ge=1, le=3650)
    transcript_days: int | None = Field(default=None, ge=1, le=3650)
    report_days: int | None = Field(default=None, ge=1, le=3650)
    action_item_days: int | None = Field(default=None, ge=1, le=3650)
    derived_days: int | None = Field(default=None, ge=1, le=3650)
    allow_ai_analysis: bool | None = None
    max_duration_minutes: int | None = Field(default=None, ge=5, le=600)
    template: dict | None = None


class PolicyOut(OutModel):
    keep_recordings: bool
    recording_days: int
    transcript_days: int
    report_days: int
    action_item_days: int
    derived_days: int
    allow_ai_analysis: bool
    max_duration_minutes: int
    template: dict


class ActivityOut(OutModel):
    id: str
    owner_name: str
    modality: str
    status: str
    classification: str
    created_at: datetime
    duration_seconds: int | None
    segments: int
    files: int
