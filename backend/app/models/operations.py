"""Phase 8: backups, security incidents and privacy requests.

- ``backup_records`` is platform-level (a backup holds every organization). Rows cannot be
  deleted (trigger); a backup only counts as valid once ``verified_at`` is set by a real restore.
- Incidents follow detection → classification → containment → investigation → recovery →
  notification → documentation → root cause → corrective measures → verification. Their timeline
  (``incident_entries``) is append-only (triggers); free text is encrypted.
- Privacy requests are the data subject's requests (Ley 1581: consultas y reclamos) with a due date.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, Enum, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.security import utcnow
from app.models.base import Base, DateTime, IdMixin, OrgScopedMixin, TimestampMixin

BACKUP_STATUS = ("en_curso", "creada", "verificada", "fallida", "eliminada")
INCIDENT_STATUS = ("detectado", "clasificado", "contenido", "en_investigacion", "recuperado", "cerrado")
INCIDENT_CATEGORIES = ("acceso_no_autorizado", "credenciales_comprometidas", "fuga_de_datos", "abuso_de_ia",
                       "integracion", "disponibilidad", "codigo_malicioso", "otro")
SEVERITIES = ("low", "medium", "high", "critical")
ENTRY_KINDS = ("nota", "estado", "contencion", "evidencia", "notificacion", "causa_raiz", "correctiva", "verificacion")
PRIVACY_KINDS = ("consulta", "correccion", "eliminacion", "revocacion", "otro")
PRIVACY_STATUS = ("recibida", "en_tramite", "resuelta", "rechazada")


class BackupRecord(Base):
    __tablename__ = "backup_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    database_name: Mapped[str] = mapped_column(String(64), nullable=False)
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(Enum(*BACKUP_STATUS, name="backup_status"), nullable=False)
    trigger: Mapped[str] = mapped_column(String(20), nullable=False)          # manual | programada
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)      # of the encrypted file
    key_fingerprint: Mapped[str | None] = mapped_column(String(16), nullable=True)
    tables: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rows: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    files: Mapped[int | None] = mapped_column(Integer, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verify_details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SecurityIncident(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    __tablename__ = "security_incidents"
    __table_args__ = (Index("ix_security_incidents_org_status", "organization_id", "status"),
                      UniqueConstraint("organization_id", "number", name="uq_security_incidents_org_number"))

    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title_enc: Mapped[str] = mapped_column(Text, nullable=False)
    description_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(Enum(*INCIDENT_CATEGORIES, name="incident_category"), nullable=False)
    severity: Mapped[str] = mapped_column(Enum(*SEVERITIES, name="incident_severity"), nullable=False)
    status: Mapped[str] = mapped_column(Enum(*INCIDENT_STATUS, name="incident_status"), nullable=False)
    owner_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    contained_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    recovered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    personal_data: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notification_required: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    root_cause_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    corrective_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    related_events: Mapped[list] = mapped_column(JSON, nullable=False)


class IncidentEntry(OrgScopedMixin, Base):
    __tablename__ = "incident_entries"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(String(36), ForeignKey("security_incidents.id", ondelete="RESTRICT"),
                                             nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    author_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    kind: Mapped[str] = mapped_column(Enum(*ENTRY_KINDS, name="incident_entry_kind"), nullable=False)
    text_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class PrivacyRequest(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    __tablename__ = "privacy_requests"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(Enum(*PRIVACY_KINDS, name="privacy_kind"), nullable=False)
    detail_enc: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Enum(*PRIVACY_STATUS, name="privacy_status"), nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    response_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
