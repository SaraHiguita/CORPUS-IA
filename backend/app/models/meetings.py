"""Phase 6: Meeting Intelligence.

Privacy model
- A meeting is visible only to its owner (the person responsible for the session) and to the
  users the owner explicitly adds (editor or viewer). Administrators with ``meetings:manage``
  see metadata (dates, status, counts) to apply retention, never titles or content.
- Everything said in a meeting is business data and personal data: titles, transcript text,
  speaker labels, participant names, items, summaries and reports are encrypted at rest
  (AES-256-GCM, AAD bound to the organization, the meeting and the purpose). Files (audio,
  video, imported transcripts) are encrypted and kept unmodified.
- Consent declarations are append-only (MySQL triggers in migration 0005).
- Retention is configured per organization and per kind of data (``MeetingPolicy``); nothing is
  kept indefinitely by default.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (JSON, BigInteger, Boolean, Date, Enum, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint)
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.core.security import utcnow
from app.models.base import Base, DateTime, IdMixin, OrgScopedMixin, TimestampMixin

MEETING_STATUS = ("programada", "en_curso", "procesando", "lista", "error")
MODALITIES = ("presencial", "virtual", "grabacion", "transcripcion")
ITEM_KINDS = ("tema", "decision", "compromiso", "riesgo", "pregunta")
CONSENT_SCOPES = ("grabacion", "transcripcion", "analisis_ia")
JOB_KINDS = ("transcribir_archivo", "transcribir_fragmento", "analizar")
JOB_STATUS = ("queued", "running", "done", "failed", "interrupted")


class MeetingPolicy(Base):
    """Per-organization retention and processing rules. Defaults are conservative."""

    __tablename__ = "meeting_policies"

    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="RESTRICT"),
                                                 primary_key=True)
    keep_recordings: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    recording_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    transcript_days: Mapped[int] = mapped_column(Integer, default=365, nullable=False)
    report_days: Mapped[int] = mapped_column(Integer, default=730, nullable=False)
    action_item_days: Mapped[int] = mapped_column(Integer, default=730, nullable=False)
    derived_days: Mapped[int] = mapped_column(Integer, default=365, nullable=False)
    allow_ai_analysis: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    max_duration_minutes: Mapped[int] = mapped_column(Integer, default=180, nullable=False)
    # Corporate template for reports: {"header": str, "footer": str, "accent": "#rrggbb"}
    template: Mapped[dict] = mapped_column(JSON, nullable=False)
    updated_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class Meeting(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    __tablename__ = "meetings"
    __table_args__ = (Index("ix_meetings_org_series", "organization_id", "series"),)

    owner_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    title_enc: Mapped[str] = mapped_column(Text, nullable=False)
    # Free label that groups related meetings (committee, project) for history and comparison.
    series: Mapped[str | None] = mapped_column(String(120), nullable=True)
    modality: Mapped[str] = mapped_column(Enum(*MODALITIES, name="meeting_modality"), nullable=False)
    platform: Mapped[str | None] = mapped_column(String(30), nullable=True)
    status: Mapped[str] = mapped_column(Enum(*MEETING_STATUS, name="meeting_status"), nullable=False)
    classification: Mapped[str] = mapped_column(
        Enum("publico", "interno", "confidencial", "restringido", name="meeting_classification"),
        default="confidencial", nullable=False)
    language: Mapped[str] = mapped_column(String(8), default="es", nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Narrative sections: {"objective": {"text_enc", "source"}, "summary": ..., ...}; source is
    # "manual", "ia" (AI interpretation, not reviewed) or "ia_revisada".
    sections_enc: Mapped[str | None] = mapped_column(LONGTEXT, nullable=True)
    capture_state: Mapped[str] = mapped_column(Enum("none", "capturing", "paused", "stopped",
                                                    name="meeting_capture_state"), default="none", nullable=False)
    ai_status: Mapped[str] = mapped_column(Enum("none", "queued", "running", "done", "failed",
                                                name="meeting_ai_status"), default="none", nullable=False)
    ai_error: Mapped[str | None] = mapped_column(String(60), nullable=True)
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    transcript_purged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    derived_purged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MeetingAccess(OrgScopedMixin, Base):
    """Users the owner shares the meeting with. The owner is implicit and not listed here."""

    __tablename__ = "meeting_access"
    __table_args__ = (UniqueConstraint("meeting_id", "user_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    meeting_id: Mapped[str] = mapped_column(String(36), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
                                         index=True)
    role: Mapped[str] = mapped_column(Enum("editor", "viewer", name="meeting_access_role"), nullable=False)
    added_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class MeetingParticipant(OrgScopedMixin, Base):
    __tablename__ = "meeting_participants"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    meeting_id: Mapped[str] = mapped_column(String(36), ForeignKey("meetings.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    name_enc: Mapped[str] = mapped_column(Text, nullable=False)
    # The label used for this person in the transcript ("Hablante 1", or the name a platform exported).
    speaker_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(Enum("manual", "transcripcion", name="meeting_participant_source"),
                                        nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class MeetingConsent(OrgScopedMixin, Base):
    """Declaration by the person responsible that participants were informed and agreed. Append-only."""

    __tablename__ = "meeting_consents"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    meeting_id: Mapped[str] = mapped_column(String(36), ForeignKey("meetings.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    declared_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    declared_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    scopes: Mapped[list] = mapped_column(JSON, nullable=False)              # subset of CONSENT_SCOPES
    method: Mapped[str] = mapped_column(Enum("verbal", "escrito", "aviso_plataforma", "otro",
                                             name="meeting_consent_method"), nullable=False)
    notice_version: Mapped[str] = mapped_column(String(20), nullable=False)
    note_enc: Mapped[str | None] = mapped_column(Text, nullable=True)


class MeetingFile(IdMixin, OrgScopedMixin, Base):
    """Original audio, video or transcript file, or the audio captured live. Never modified."""

    __tablename__ = "meeting_files"

    meeting_id: Mapped[str] = mapped_column(String(36), ForeignKey("meetings.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    kind: Mapped[str] = mapped_column(Enum("audio", "video", "transcripcion", "captura", name="meeting_file_kind"),
                                      nullable=False)
    name_enc: Mapped[str] = mapped_column(Text, nullable=False)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    storage_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    # Live capture: one encrypted file per chunk; durations in ms, in order.
    chunks: Mapped[list | None] = mapped_column(JSON, nullable=True)
    uploaded_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    purged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    purge_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)


class MeetingSegment(OrgScopedMixin, Base):
    __tablename__ = "meeting_segments"
    __table_args__ = (Index("ix_meeting_segments_meeting_seq", "meeting_id", "seq"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    meeting_id: Mapped[str] = mapped_column(String(36), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    speaker_enc: Mapped[str] = mapped_column(Text, nullable=False)
    text_enc: Mapped[str] = mapped_column(Text, nullable=False)
    # Set when a person corrects the text: the first version is kept.
    original_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(Enum("stt", "importado", "captura", name="meeting_segment_source"),
                                        nullable=False)
    edited_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MeetingItem(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    """Topics, decisions, commitments, risks and open questions.

    ``origin`` says who produced it (a person or the AI); ``review`` says whether a person
    confirmed it. AI proposals stay "propuesto" until someone confirms them, and only confirmed
    or manual items are presented as facts in reports."""

    __tablename__ = "meeting_items"
    __table_args__ = (Index("ix_meeting_items_meeting_kind", "meeting_id", "kind"),
                      Index("ix_meeting_items_org_status_due", "organization_id", "status", "due_date"))

    meeting_id: Mapped[str] = mapped_column(String(36), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(Enum(*ITEM_KINDS, name="meeting_item_kind"), nullable=False)
    text_enc: Mapped[str] = mapped_column(Text, nullable=False)
    detail_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision_state: Mapped[str | None] = mapped_column(Enum("acordada", "propuesta", "pendiente",
                                                            name="meeting_decision_state"), nullable=True)
    origin: Mapped[str] = mapped_column(Enum("manual", "ia", name="meeting_item_origin"), nullable=False)
    review: Mapped[str] = mapped_column(Enum("propuesto", "confirmado", "descartado", name="meeting_item_review"),
                                        nullable=False)
    # Evidence: transcript segment ids (validated to belong to this meeting) and the quoted words.
    evidence: Mapped[list] = mapped_column(JSON, nullable=False)
    evidence_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Commitments only
    responsible_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"),
                                                            nullable=True, index=True)
    responsible_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str | None] = mapped_column(Enum("pendiente", "en_curso", "completado", "cancelado",
                                                    name="meeting_item_status"), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MeetingReport(IdMixin, OrgScopedMixin, Base):
    """A generated report: an encrypted snapshot of the content at generation time."""

    __tablename__ = "meeting_reports"

    meeting_id: Mapped[str] = mapped_column(String(36), ForeignKey("meetings.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    template: Mapped[str] = mapped_column(String(30), nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    content_enc: Mapped[str] = mapped_column(LONGTEXT, nullable=False)


class MeetingDocument(OrgScopedMixin, Base):
    __tablename__ = "meeting_documents"
    __table_args__ = (UniqueConstraint("meeting_id", "document_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    meeting_id: Mapped[str] = mapped_column(String(36), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False)
    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id", ondelete="CASCADE"),
                                             nullable=False, index=True)
    added_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class MeetingJob(IdMixin, OrgScopedMixin, Base):
    """Background work (transcription, AI analysis): what the panel lists as pending processing."""

    __tablename__ = "meeting_jobs"
    __table_args__ = (Index("ix_meeting_jobs_status", "status"),)

    meeting_id: Mapped[str] = mapped_column(String(36), ForeignKey("meetings.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    kind: Mapped[str] = mapped_column(Enum(*JOB_KINDS, name="meeting_job_kind"), nullable=False)
    status: Mapped[str] = mapped_column(Enum(*JOB_STATUS, name="meeting_job_status"), nullable=False)
    requested_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    progress: Mapped[int] = mapped_column(Integer, default=0, nullable=False)   # percent
    error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
