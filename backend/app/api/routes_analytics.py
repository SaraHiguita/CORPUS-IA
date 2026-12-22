"""Business intelligence (phase 4): datasets, validated queries, saved analyses, indicators and
reports. Organization, department and permissions come from the session only."""

from __future__ import annotations

import hashlib
import json
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, require
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.models import Analysis, Dataset, Department, Indicator, User
from app.schemas.analytics import (AnalysisIn, AnalysisOut, AnalysisUpdateIn, DatasetOut, DatasetUpdateIn, ExportIn,
                                   IndicatorIn, IndicatorOut, IndicatorUpdateIn, PreviewOut, QueryResult, QuerySpec)
from app.schemas.common import Message
from app.schemas.documents import Classification, Visibility
from app.services import analytics, audit, datasets, insights, reports

router = APIRouter(prefix="/api/analytics", tags=["analytics"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ORIGINAL_MEDIA = {"csv": "text/csv; charset=utf-8", "xlsx": XLSX}


def _dep(ctx: AuthContext) -> str | None:
    return ctx.membership.department_id


def _names(db: Session, user_ids: set[str]) -> dict[str, str]:
    if not user_ids:
        return {}
    return dict(db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids))).all())


def _attachment(filename: str) -> str:
    fallback = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "._-") else "_" for ch in filename)
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename)}"


def _file(data: bytes, media: str, filename: str) -> Response:
    return Response(content=data, media_type=media,
                    headers={"Content-Disposition": _attachment(filename), "Cache-Control": "no-store"})


# ---------------------------------------------------------------- datasets

def _dataset_out(db: Session, ctx: AuthContext, items: list[Dataset]) -> list[DatasetOut]:
    names = _names(db, {d.uploaded_by for d in items})
    dep_ids = {d.department_id for d in items if d.department_id}
    deps = dict(db.execute(select(Department.id, Department.name).where(Department.id.in_(dep_ids))).all()) \
        if dep_ids else {}
    actor = ctx.actor_ctx()
    return [DatasetOut(id=d.id, title=d.title, description=d.description, original_filename=d.original_filename,
                       file_type=d.file_type, sheet_name=d.sheet_name, size_bytes=d.size_bytes, row_count=d.row_count,
                       columns=d.columns, classification=d.classification, visibility=d.visibility,
                       department_id=d.department_id, department=deps.get(d.department_id),
                       uploaded_by=d.uploaded_by, uploaded_by_name=names.get(d.uploaded_by), created_at=d.created_at,
                       can_edit=datasets.can_edit(actor, d)) for d in items]


@router.get("/datasets", response_model=list[DatasetOut])
def list_datasets(ctx: AuthContext = Depends(require("analytics:use")), db: Session = Depends(get_db)):
    q = datasets.visible_datasets(ctx.actor_ctx(), _dep(ctx)).order_by(Dataset.created_at.desc()).limit(500)
    return _dataset_out(db, ctx, list(db.scalars(q)))


@router.post("/datasets", response_model=DatasetOut, status_code=201)
async def upload_dataset(file: UploadFile = File(...), title: str | None = Form(None, max_length=200),
                         description: str | None = Form(None, max_length=1000),
                         classification: Classification = Form("interno"),
                         visibility: Visibility = Form("organization"),
                         department_id: str | None = Form(None, max_length=36),
                         ctx: AuthContext = Depends(require("datasets:upload")), db: Session = Depends(get_db)):
    limit = get_settings().max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise AppError(413, "payload_too_large", "El archivo supera el tamaño máximo de 20 MB.")
    ds = datasets.upload(db, ctx.actor_ctx(), file.filename or "datos", data, title, description, classification,
                         visibility, department_id or None)
    return _dataset_out(db, ctx, [ds])[0]


@router.get("/datasets/{dataset_id}", response_model=DatasetOut)
def get_dataset(dataset_id: str, ctx: AuthContext = Depends(require("analytics:use")), db: Session = Depends(get_db)):
    return _dataset_out(db, ctx, [datasets.get_dataset(db, ctx.actor_ctx(), _dep(ctx), dataset_id)])[0]


@router.get("/datasets/{dataset_id}/preview", response_model=PreviewOut)
def preview(dataset_id: str, limit: int = Query(50, ge=1, le=200), ctx: AuthContext = Depends(require("analytics:use")),
            db: Session = Depends(get_db)):
    ds = datasets.get_dataset(db, ctx.actor_ctx(), _dep(ctx), dataset_id)
    return PreviewOut(columns=ds.columns, rows=datasets.preview(db, ds, limit))


@router.get("/datasets/{dataset_id}/download")
def download_dataset(dataset_id: str, ctx: AuthContext = Depends(require("analytics:use")),
                     db: Session = Depends(get_db)):
    ds = datasets.get_dataset(db, ctx.actor_ctx(), _dep(ctx), dataset_id)
    data = datasets.read_original(ds)
    audit.record("datasets.download", "success", ctx.actor(), resource_type="dataset", resource_id=ds.id)
    return _file(data, ORIGINAL_MEDIA[ds.file_type], ds.original_filename)


@router.patch("/datasets/{dataset_id}", response_model=DatasetOut)
def update_dataset(dataset_id: str, body: DatasetUpdateIn, ctx: AuthContext = Depends(require("datasets:upload")),
                   db: Session = Depends(get_db)):
    ds = datasets.update(db, ctx.actor_ctx(), _dep(ctx), dataset_id, title=body.title, description=body.description,
                         classification=body.classification, visibility=body.visibility,
                         new_department_id=body.department_id,
                         set_department="department_id" in body.model_fields_set, column_names=body.column_names)
    return _dataset_out(db, ctx, [ds])[0]


@router.delete("/datasets/{dataset_id}", response_model=Message)
def delete_dataset(dataset_id: str, ctx: AuthContext = Depends(require("datasets:upload")),
                   db: Session = Depends(get_db)):
    datasets.delete(db, ctx.actor_ctx(), _dep(ctx), dataset_id)
    return Message()


# ---------------------------------------------------------------- queries

def _spec_hash(spec: QuerySpec) -> str:
    return hashlib.sha256(json.dumps(spec.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()[:16]


@router.post("/datasets/{dataset_id}/query", response_model=QueryResult)
def run_query(dataset_id: str, spec: QuerySpec, ctx: AuthContext = Depends(require("analytics:use")),
              db: Session = Depends(get_db)):
    actor = ctx.actor_ctx()
    ds = datasets.get_dataset(db, actor, _dep(ctx), dataset_id)
    result = analytics.run(ds, spec, actor)
    audit.record("analytics.query", "success", ctx.actor(), resource_type="dataset", resource_id=ds.id,
                 details={"spec": _spec_hash(spec), "measures": len(spec.measures), "groups": len(spec.group_by),
                          "filters": len(spec.filters), "rows": len(result.rows)})
    return result


def _export(db: Session, ctx: AuthContext, ds: Dataset, title: str, spec: QuerySpec, chart: str, fmt: str,
            resource: tuple[str, str]) -> Response:
    actor = ctx.actor_ctx()
    result = analytics.run(ds, spec, actor)
    meta = reports.ReportMeta(title=title, organization=ctx.org.name, generated_by=ctx.user.full_name,
                              classification=ds.classification, source=f"{ds.title} ({ds.row_count:,} filas)",
                              details=analytics.describe(ds, spec))
    data = reports.to_xlsx(result, meta) if fmt == "xlsx" else reports.to_pdf(result, meta, chart)
    audit.record("reports.export", "success", ctx.actor(), resource_type=resource[0], resource_id=resource[1],
                 details={"format": fmt, "classification": ds.classification, "rows": len(result.rows)})
    safe_title = "".join(ch for ch in title if ch.isalnum() or ch in " -_").strip()[:80] or "informe"
    return _file(data, XLSX if fmt == "xlsx" else "application/pdf", f"{safe_title}.{fmt}")


@router.post("/datasets/{dataset_id}/export")
def export_query(dataset_id: str, body: ExportIn, ctx: AuthContext = Depends(require("analytics:use")),
                 db: Session = Depends(get_db)):
    ds = datasets.get_dataset(db, ctx.actor_ctx(), _dep(ctx), dataset_id)
    return _export(db, ctx, ds, body.title, body.spec, body.chart, body.format, ("dataset", ds.id))


# ---------------------------------------------------------------- saved analyses

def _analysis_out(db: Session, ctx: AuthContext, items: list[tuple[Analysis, Dataset]]) -> list[AnalysisOut]:
    names = _names(db, {a.created_by for a, _ in items})
    actor = ctx.actor_ctx()
    return [AnalysisOut(id=a.id, dataset_id=d.id, dataset_title=d.title, name=a.name, spec=a.spec, chart=a.chart,
                        shared=a.shared, created_by=a.created_by, created_by_name=names.get(a.created_by),
                        created_at=a.created_at, updated_at=a.updated_at, can_edit=insights.can_edit(actor, a))
            for a, d in items]


@router.get("/analyses", response_model=list[AnalysisOut])
def list_analyses(ctx: AuthContext = Depends(require("analytics:use")), db: Session = Depends(get_db)):
    return _analysis_out(db, ctx, insights.list_analyses(db, ctx.actor_ctx(), _dep(ctx)))


@router.post("/analyses", response_model=AnalysisOut, status_code=201)
def create_analysis(body: AnalysisIn, ctx: AuthContext = Depends(require("analytics:use")),
                    db: Session = Depends(get_db)):
    item = insights.create_analysis(db, ctx.actor_ctx(), _dep(ctx), body.dataset_id, body.name, body.spec,
                                    body.chart, body.shared)
    return _analysis_out(db, ctx, [item])[0]


@router.get("/analyses/{analysis_id}", response_model=AnalysisOut)
def get_analysis(analysis_id: str, ctx: AuthContext = Depends(require("analytics:use")),
                 db: Session = Depends(get_db)):
    return _analysis_out(db, ctx, [insights.get_analysis(db, ctx.actor_ctx(), _dep(ctx), analysis_id)])[0]


@router.patch("/analyses/{analysis_id}", response_model=AnalysisOut)
def update_analysis(analysis_id: str, body: AnalysisUpdateIn, ctx: AuthContext = Depends(require("analytics:use")),
                    db: Session = Depends(get_db)):
    item = insights.update_analysis(db, ctx.actor_ctx(), _dep(ctx), analysis_id, name=body.name, spec=body.spec,
                                    chart=body.chart, shared=body.shared)
    return _analysis_out(db, ctx, [item])[0]


@router.delete("/analyses/{analysis_id}", response_model=Message)
def delete_analysis(analysis_id: str, ctx: AuthContext = Depends(require("analytics:use")),
                    db: Session = Depends(get_db)):
    insights.delete_analysis(db, ctx.actor_ctx(), _dep(ctx), analysis_id)
    return Message()


@router.get("/analyses/{analysis_id}/export")
def export_analysis(analysis_id: str, format: str = Query(pattern="^(xlsx|pdf)$"),  # noqa: A002
                    ctx: AuthContext = Depends(require("analytics:use")), db: Session = Depends(get_db)):
    a, ds = insights.get_analysis(db, ctx.actor_ctx(), _dep(ctx), analysis_id)
    return _export(db, ctx, ds, a.name, QuerySpec.model_validate(a.spec), a.chart, format, ("analysis", a.id))


# ---------------------------------------------------------------- indicators

def _indicator_out(db: Session, ctx: AuthContext, items: list[tuple[Indicator, Dataset]]) -> list[IndicatorOut]:
    names = _names(db, {i.created_by for i, _ in items})
    actor = ctx.actor_ctx()
    out = []
    for ind, ds in items:
        stats = insights.compute(ind, ds)
        cols = datasets.column_map(ds)
        out.append(IndicatorOut(
            id=ind.id, dataset_id=ds.id, dataset_title=ds.title, name=ind.name, agg=ind.agg,
            value_column=ind.value_column, value_column_name=cols.get(ind.value_column, {}).get("name"),
            date_column=ind.date_column, date_column_name=cols.get(ind.date_column, {}).get("name", ind.date_column),
            granularity=ind.granularity, target=float(ind.target) if ind.target is not None else None,
            direction=ind.direction, unit=ind.unit, shared=ind.shared, can_edit=insights.can_edit(actor, ind),
            created_by_name=names.get(ind.created_by), series=stats.series, latest=stats.latest,
            previous=stats.previous, change_pct=stats.change_pct, partial_period=stats.partial_period,
            trend=stats.trend, trend_pct=stats.trend_pct, target_status=stats.target_status,
            anomalies=stats.anomalies))
    return out


@router.get("/indicators", response_model=list[IndicatorOut])
def list_indicators(ctx: AuthContext = Depends(require("analytics:use")), db: Session = Depends(get_db)):
    return _indicator_out(db, ctx, insights.list_indicators(db, ctx.actor_ctx(), _dep(ctx)))


@router.post("/indicators", response_model=IndicatorOut, status_code=201)
def create_indicator(body: IndicatorIn, ctx: AuthContext = Depends(require("analytics:use")),
                     db: Session = Depends(get_db)):
    item = insights.create_indicator(db, ctx.actor_ctx(), _dep(ctx), dataset_id=body.dataset_id, name=body.name,
                                     agg=body.agg, value_column=body.value_column, date_column=body.date_column,
                                     granularity=body.granularity, target=body.target, direction=body.direction,
                                     unit=body.unit, shared=body.shared)
    return _indicator_out(db, ctx, [item])[0]


@router.patch("/indicators/{indicator_id}", response_model=IndicatorOut)
def update_indicator(indicator_id: str, body: IndicatorUpdateIn, ctx: AuthContext = Depends(require("analytics:use")),
                     db: Session = Depends(get_db)):
    fields = {k: getattr(body, k) for k in body.model_fields_set}
    item = insights.update_indicator(db, ctx.actor_ctx(), _dep(ctx), indicator_id, fields)
    return _indicator_out(db, ctx, [item])[0]


@router.delete("/indicators/{indicator_id}", response_model=Message)
def delete_indicator(indicator_id: str, ctx: AuthContext = Depends(require("analytics:use")),
                     db: Session = Depends(get_db)):
    insights.delete_indicator(db, ctx.actor_ctx(), _dep(ctx), indicator_id)
    return Message()


@router.get("/reports/executive")
def executive_report(ctx: AuthContext = Depends(require("analytics:use")), db: Session = Depends(get_db)):
    items = insights.list_indicators(db, ctx.actor_ctx(), _dep(ctx))
    blocks = []
    for ind, ds in items:
        st = insights.compute(ind, ds)
        blocks.append(reports.IndicatorBlock(
            name=ind.name, source=ds.title, unit=ind.unit, granularity=ind.granularity,
            periods=[p.period for p in st.series], values=[p.value for p in st.series],
            latest_period=st.latest.period if st.latest else None, latest=st.latest.value if st.latest else None,
            previous=st.previous.value if st.previous else None, change_pct=st.change_pct,
            partial=st.partial_period, trend=st.trend, trend_pct=st.trend_pct,
            target=float(ind.target) if ind.target is not None else None, target_status=st.target_status,
            direction=ind.direction, anomalies=[p.period for p in st.series if p.anomaly]))
    classification = reports.highest_classification([ds.classification for _, ds in items])
    meta = reports.ReportMeta(title="Informe ejecutivo de indicadores", organization=ctx.org.name,
                              generated_by=ctx.user.full_name, classification=classification,
                              source=f"{len({ds.id for _, ds in items})} conjunto(s) de datos de la organización",
                              details=[])
    data = reports.executive_pdf(blocks, meta)
    audit.record("reports.export", "success", ctx.actor(), resource_type="report", resource_id="executive",
                 details={"format": "pdf", "classification": classification, "indicators": len(blocks)})
    return _file(data, "application/pdf", "informe-ejecutivo.pdf")
