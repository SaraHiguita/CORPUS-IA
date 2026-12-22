"""Phase 2: AI policy per organization, conversations, messages and token usage.

Message content is encrypted at rest (AES-256-GCM, see core/crypto.py). ``api_content_enc``
keeps the exact content blocks exchanged with the model provider so later turns replay the
history unchanged (required by the provider for thinking blocks and citations).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.security import utcnow
from app.models.base import Base, DateTime, IdMixin, OrgScopedMixin, TimestampMixin

CLASSIFICATIONS = ("publico", "interno", "confidencial", "restringido")


class OrgAiSettings(Base):
    """Explicit, audited authorization to use the AI provider. Disabled until an owner enables it."""

    __tablename__ = "org_ai_settings"

    organization_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id", ondelete="RESTRICT"),
                                                 primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allow_documents: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Highest document classification that may be sent to the provider. "restringido" never is.
    max_classification: Mapped[str] = mapped_column(Enum("publico", "interno", "confidencial",
                                                         name="ai_max_classification"),
                                                    default="confidencial", nullable=False)
    monthly_token_limit: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    authorized_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    authorized_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class Conversation(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    """Private to its author: not even administrators can read it."""

    __tablename__ = "conversations"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    title_enc: Mapped[str] = mapped_column(Text, nullable=False)
    # Phase 6: a conversation about one meeting (its contextual chat). None = general assistant.
    meeting_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("meetings.id", ondelete="CASCADE"),
                                                   nullable=True, index=True)

    messages: Mapped[list[ChatMessage]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", passive_deletes=True,
        order_by="ChatMessage.id")


class ChatMessage(OrgScopedMixin, Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(String(36), ForeignKey("conversations.id", ondelete="CASCADE"),
                                                 nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    role: Mapped[str] = mapped_column(Enum("user", "assistant", name="chat_role"), nullable=False)
    status: Mapped[str] = mapped_column(Enum("complete", "refused", "error", name="chat_status"),
                                        default="complete", nullable=False)
    # What the user sees: {"text": ..., "citations": [...], "sources": [...]}
    display_enc: Mapped[str] = mapped_column(LONGTEXT, nullable=False)
    # Exactly what was sent to / received from the provider (None = never replayed)
    api_content_enc: Mapped[str | None] = mapped_column(LONGTEXT, nullable=True)
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    stop_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    redactions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class AiUsage(OrgScopedMixin, Base):
    """Token accounting per request. Kept when a conversation is deleted (cost and audit)."""

    __tablename__ = "ai_usage"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    documents_sent: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
