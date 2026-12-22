"""Phase 7: meeting platform connectors (Microsoft Teams, Google Meet, Zoom).

Security model
- An organization administrator (``integrations:manage``) registers the organization's own OAuth
  application for each platform: client id (not secret), client secret (encrypted, write-only,
  never returned by the API) and, for Microsoft, the tenant.
- Each person connects their own account with the platform's official OAuth flow (authorization
  code + PKCE). Only delegated, read-only permissions are requested; CORPUS never asks for or
  stores account passwords or meeting passwords.
- Access and refresh tokens are encrypted (AES-256-GCM, AAD bound to organization, connection and
  purpose) and only used server-side for the person who granted them.
- ``last_success_at`` / ``last_check_at`` record real calls to the platform. A connector without
  them has never been proven against the platform and the interface says so.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, Enum, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, DateTime, IdMixin, OrgScopedMixin, TimestampMixin

PROVIDERS = ("teams", "meet", "zoom")
CONNECTION_STATUS = ("active", "expired", "revoked", "error")


class MeetingConnector(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    __tablename__ = "meeting_connectors"
    __table_args__ = (UniqueConstraint("organization_id", "provider"),)

    provider: Mapped[str] = mapped_column(Enum(*PROVIDERS, name="connector_provider"), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    client_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    client_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Microsoft Entra tenant (GUID or verified domain). Unused by Google and Zoom.
    tenant: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Recordings are larger and more sensitive than transcripts: off unless the organization opts in.
    import_recordings: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_check_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)


class MeetingConnection(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    """One person's authorization for one platform."""

    __tablename__ = "meeting_connections"
    __table_args__ = (UniqueConstraint("connector_id", "user_id"),)

    connector_id: Mapped[str] = mapped_column(String(36), ForeignKey("meeting_connectors.id", ondelete="CASCADE"),
                                              nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(Enum(*PROVIDERS, name="connector_provider"), nullable=False)
    status: Mapped[str] = mapped_column(Enum(*CONNECTION_STATUS, name="connection_status"), nullable=False)
    account_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    refresh_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    scopes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)


class ConnectorOAuthState(OrgScopedMixin, Base):
    """A pending authorization: single use, ten minutes, bound to the person and the session."""

    __tablename__ = "connector_oauth_states"

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    provider: Mapped[str] = mapped_column(Enum(*PROVIDERS, name="connector_provider"), nullable=False)
    verifier_enc: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MeetingImport(OrgScopedMixin, Base):
    """What was brought from a platform into which meeting (prevents silent duplicates)."""

    __tablename__ = "meeting_imports"
    __table_args__ = (UniqueConstraint("user_id", "provider", "artifact_hash"),
                      Index("ix_meeting_imports_meeting", "meeting_id"))

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    provider: Mapped[str] = mapped_column(Enum(*PROVIDERS, name="connector_provider"), nullable=False)
    # sha256 of provider + meeting reference + artifact id: the identifiers themselves are not kept.
    artifact_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(Enum("transcripcion", "grabacion", name="import_kind"), nullable=False)
    meeting_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("meetings.id", ondelete="SET NULL"),
                                                   nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
