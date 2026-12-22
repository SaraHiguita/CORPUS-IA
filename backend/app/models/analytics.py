"""Phase 4: business data (datasets), saved analyses and indicators.

A dataset is a table the organization uploads (CSV or Excel). The original file is stored
encrypted and never modified; its rows are stored as JSON keyed by generated column keys
(``c0``, ``c1``...), so user-supplied column names never reach SQL.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import JSON, BigInteger, Boolean, Enum, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, OrgScopedMixin, TimestampMixin

CLASSIFICATION = Enum("publico", "interno", "confidencial", "restringido", name="dataset_classification")
VISIBILITY = Enum("organization", "department", "private", name="dataset_visibility")


class Dataset(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    __tablename__ = "datasets"

    uploaded_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(Enum("csv", "xlsx", name="dataset_type"), nullable=False)
    sheet_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    classification: Mapped[str] = mapped_column(CLASSIFICATION, default="interno", nullable=False)
    visibility: Mapped[str] = mapped_column(VISIBILITY, default="organization", nullable=False)
    department_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("departments.id", ondelete="SET NULL"),
                                                      nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    # [{"key": "c0", "name": "Fecha", "type": "date"|"number"|"text", "empty": 3}]
    columns: Mapped[list] = mapped_column(JSON, nullable=False)


class DatasetRow(OrgScopedMixin, Base):
    __tablename__ = "dataset_rows"
    __table_args__ = (Index("ix_dataset_rows_dataset_row", "dataset_id", "row_num"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    dataset_id: Mapped[str] = mapped_column(String(36), ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False)
    row_num: Mapped[int] = mapped_column(Integer, nullable=False)
    # {"c0": "2026-01-31", "c1": 1250.5, "c2": "Bogotá"}; empty cells are omitted (SQL NULL when read).
    data: Mapped[dict] = mapped_column(JSON, nullable=False)


class Analysis(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    """A saved, validated query specification (never SQL) plus how to chart it."""

    __tablename__ = "analyses"

    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    dataset_id: Mapped[str] = mapped_column(String(36), ForeignKey("datasets.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    spec: Mapped[dict] = mapped_column(JSON, nullable=False)
    chart: Mapped[str] = mapped_column(Enum("table", "bar", "line", name="analysis_chart"), nullable=False)
    shared: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Indicator(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    """A KPI: one aggregate of a dataset over time (by a date column)."""

    __tablename__ = "indicators"

    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    dataset_id: Mapped[str] = mapped_column(String(36), ForeignKey("datasets.id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    agg: Mapped[str] = mapped_column(Enum("sum", "avg", "count", "min", "max", "count_distinct",
                                          name="indicator_agg"), nullable=False)
    value_column: Mapped[str | None] = mapped_column(String(8), nullable=True)
    date_column: Mapped[str] = mapped_column(String(8), nullable=False)
    granularity: Mapped[str] = mapped_column(Enum("day", "week", "month", "quarter", "year",
                                                  name="indicator_granularity"), nullable=False)
    target: Mapped[Decimal | None] = mapped_column(Numeric(20, 4), nullable=True)
    direction: Mapped[str] = mapped_column(Enum("up", "down", name="indicator_direction"), default="up",
                                           nullable=False)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    shared: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
