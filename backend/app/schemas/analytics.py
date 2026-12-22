"""Phase 4 schemas. ``QuerySpec`` is the only way to ask the analytics engine for data: a closed,
validated structure (never SQL). It is also the format an AI provider will be asked to produce
for natural-language questions, so the same validation applies to people and to models."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from app.schemas.common import OutModel, StrictModel
from app.schemas.documents import Classification, Visibility

ColumnKey = Annotated[str, StringConstraints(pattern=r"^c\d{1,3}$")]
Agg = Literal["sum", "avg", "count", "min", "max", "count_distinct"]
Granularity = Literal["day", "week", "month", "quarter", "year"]
FilterOp = Literal["eq", "ne", "gt", "gte", "lt", "lte", "contains", "in", "between", "empty", "not_empty"]
Scalar = str | float | int


class Measure(StrictModel):
    agg: Agg
    column: ColumnKey | None = None


class GroupBy(StrictModel):
    column: ColumnKey
    granularity: Granularity | None = None


class Filter(StrictModel):
    column: ColumnKey
    op: FilterOp
    value: Scalar | list[Scalar] | None = None

    @model_validator(mode="after")
    def _shape(self) -> Filter:
        if self.op in ("empty", "not_empty"):
            self.value = None
        elif self.op == "in":
            if not isinstance(self.value, list) or not 1 <= len(self.value) <= 50:
                raise ValueError("El filtro 'en' necesita una lista de 1 a 50 valores.")
        elif self.op == "between":
            if not isinstance(self.value, list) or len(self.value) != 2:
                raise ValueError("El filtro 'entre' necesita dos valores.")
        elif self.value is None or isinstance(self.value, list):
            raise ValueError("El filtro necesita un valor.")
        values = self.value if isinstance(self.value, list) else [self.value]
        if any(isinstance(v, str) and len(v) > 200 for v in values):
            raise ValueError("Los valores de los filtros no pueden superar 200 caracteres.")
        return self


class Sort(StrictModel):
    by: Literal["group", "measure"]
    index: int = Field(default=0, ge=0, le=4)
    dir: Literal["asc", "desc"] = "desc"


class QuerySpec(StrictModel):
    measures: list[Measure] = Field(min_length=1, max_length=5)
    group_by: list[GroupBy] = Field(default_factory=list, max_length=2)
    filters: list[Filter] = Field(default_factory=list, max_length=10)
    sort: Sort | None = None
    limit: int = Field(default=100, ge=1, le=1000)


class ResultColumn(OutModel):
    key: str
    label: str
    kind: Literal["group", "measure"]
    type: Literal["text", "number", "date"]


class QueryResult(OutModel):
    columns: list[ResultColumn]
    rows: list[list[str | float | int | None]]
    truncated: bool


# ---------------------------------------------------------------- datasets

class DatasetColumnOut(OutModel):
    key: str
    name: str
    type: Literal["text", "number", "date"]
    empty: int


class DatasetOut(OutModel):
    id: str
    title: str
    description: str | None
    original_filename: str
    file_type: str
    sheet_name: str | None
    size_bytes: int
    row_count: int
    columns: list[DatasetColumnOut]
    classification: str
    visibility: str
    department_id: str | None
    department: str | None
    uploaded_by: str
    uploaded_by_name: str | None
    created_at: datetime
    can_edit: bool


class DatasetUpdateIn(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    classification: Classification | None = None
    visibility: Visibility | None = None
    department_id: str | None = Field(default=None, max_length=36)
    column_names: dict[str, str] | None = Field(default=None, max_length=100)


class PreviewOut(OutModel):
    columns: list[DatasetColumnOut]
    rows: list[dict]


# ---------------------------------------------------------------- analyses

Chart = Literal["table", "bar", "line"]


class AnalysisIn(StrictModel):
    dataset_id: str = Field(max_length=36)
    name: str = Field(min_length=1, max_length=200)
    spec: QuerySpec
    chart: Chart = "table"
    shared: bool = False


class AnalysisUpdateIn(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    spec: QuerySpec | None = None
    chart: Chart | None = None
    shared: bool | None = None


class AnalysisOut(OutModel):
    id: str
    dataset_id: str
    dataset_title: str
    name: str
    spec: QuerySpec
    chart: Chart
    shared: bool
    created_by: str
    created_by_name: str | None
    created_at: datetime
    updated_at: datetime
    can_edit: bool


class ExportIn(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    spec: QuerySpec
    chart: Chart = "table"
    format: Literal["xlsx", "pdf"]


# ---------------------------------------------------------------- indicators

class IndicatorIn(StrictModel):
    dataset_id: str = Field(max_length=36)
    name: str = Field(min_length=1, max_length=200)
    agg: Agg
    value_column: ColumnKey | None = None
    date_column: ColumnKey
    granularity: Granularity = "month"
    target: Decimal | None = Field(default=None, max_digits=20, decimal_places=4)
    direction: Literal["up", "down"] = "up"
    unit: str | None = Field(default=None, max_length=20)
    shared: bool = False


class IndicatorUpdateIn(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    target: Decimal | None = Field(default=None, max_digits=20, decimal_places=4)
    direction: Literal["up", "down"] | None = None
    unit: str | None = Field(default=None, max_length=20)
    granularity: Granularity | None = None
    shared: bool | None = None


class SeriesPoint(OutModel):
    period: str
    value: float | None
    anomaly: bool = False
    zscore: float | None = None


class IndicatorOut(OutModel):
    id: str
    dataset_id: str
    dataset_title: str
    name: str
    agg: Agg
    value_column: str | None
    value_column_name: str | None
    date_column: str
    date_column_name: str
    granularity: Granularity
    target: float | None
    direction: Literal["up", "down"]
    unit: str | None
    shared: bool
    can_edit: bool
    created_by_name: str | None
    # Computed from the data, never invented:
    series: list[SeriesPoint]
    latest: SeriesPoint | None
    previous: SeriesPoint | None
    change_pct: float | None
    partial_period: bool
    trend: Literal["up", "down", "flat"] | None
    trend_pct: float | None
    target_status: Literal["met", "not_met"] | None
    anomalies: int
