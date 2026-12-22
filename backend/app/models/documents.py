"""Phase 3: documents and their searchable text fragments.

The original file is stored encrypted outside the web root and is never modified.
Chunks hold extracted text for full-text search (MySQL FULLTEXT, created in the migration).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Enum, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.security import utcnow
from app.models.base import Base, DateTime, IdMixin, OrgScopedMixin, TimestampMixin


class Document(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    __tablename__ = "documents"

    uploaded_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(Enum("pdf", "docx", "txt", "md", "csv", name="document_type"),
                                           nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    classification: Mapped[str] = mapped_column(
        Enum("publico", "interno", "confidencial", "restringido", name="document_classification"),
        default="interno", nullable=False)
    visibility: Mapped[str] = mapped_column(Enum("organization", "department", "private", name="document_visibility"),
                                            default="organization", nullable=False)
    department_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("departments.id", ondelete="SET NULL"),
                                                      nullable=True)
    status: Mapped[str] = mapped_column(Enum("ready", "no_text", "failed", name="document_status"), nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    chunks: Mapped[list[DocumentChunk]] = relationship(back_populates="document", cascade="all, delete-orphan",
                                                       passive_deletes=True)


class DocumentChunk(OrgScopedMixin, Base):
    __tablename__ = "document_chunks"
    # Declared so autogenerate does not try to drop it (created in migration 0002).
    __table_args__ = (Index("ft_document_chunks_text", "text", mysql_prefix="FULLTEXT"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id", ondelete="CASCADE"),
                                             nullable=False, index=True)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)

    document: Mapped[Document] = relationship(back_populates="chunks")


class KnowledgeBase(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    """A named collection of documents (phase 9). Grouping only: it never grants access, so a
    document in a knowledge base is still visible only to whoever could already see it."""

    __tablename__ = "knowledge_bases"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_knowledge_bases_org_name"),)

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)


class KnowledgeBaseDocument(OrgScopedMixin, Base):
    __tablename__ = "knowledge_base_documents"

    knowledge_base_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
                                                   primary_key=True)
    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id", ondelete="CASCADE"),
                                             primary_key=True, index=True)
    added_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
