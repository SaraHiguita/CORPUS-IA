"""Phase 3: documents and their searchable text fragments.

The original file is stored encrypted outside the web root and is never modified.
Chunks hold extracted text for full-text search (MySQL FULLTEXT, created in the migration).
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Enum, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IdMixin, OrgScopedMixin, TimestampMixin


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
