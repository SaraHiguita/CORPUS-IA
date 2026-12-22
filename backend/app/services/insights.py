"""Saved analyses and indicators (phase 4).

Visibility: an analysis or indicator is visible when the user can see its dataset AND
(they created it OR it is shared). Hiding or restricting the dataset hides everything built
on it. Only the creator or a ``datasets:manage`` holder can change or delete it.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.errors import forbidden, not_found
from app.models import Analysis, Dataset, Indicator
from app.schemas.analytics import QuerySpec
from app.services import analytics, audit, datasets
from app.services.organizations import ActorCtx


def _visible(model, ctx: ActorCtx, department_id: str | None):
    return (select(model, Dataset).join(Dataset, Dataset.id == model.dataset_id)
            .where(model.organization_id == ctx.org_id, datasets.access_filter(ctx, department_id),
                   or_(model.created_by == ctx.user_id, model.shared.is_(True))))


def can_edit(ctx: ActorCtx, item: Analysis | Indicator) -> bool:
    return item.created_by == ctx.user_id or "datasets:manage" in ctx.permissions


def _ensure_edit(ctx: ActorCtx, item, action: str, kind: str) -> None:
    if not can_edit(ctx, item):
        audit.record(action, "denied", ctx.actor(), resource_type=kind, resource_id=item.id)
        raise forbidden("Solo quien lo creó o un gestor de datos puede modificarlo.")


# ---------------------------------------------------------------- analyses

def list_analyses(db: Session, ctx: ActorCtx, department_id: str | None) -> list[tuple[Analysis, Dataset]]:
    q = _visible(Analysis, ctx, department_id).order_by(Analysis.updated_at.desc()).limit(500)
    return [(a, d) for a, d in db.execute(q).all()]


def get_analysis(db: Session, ctx: ActorCtx, department_id: str | None, analysis_id: str) -> tuple[Analysis, Dataset]:
    row = db.execute(_visible(Analysis, ctx, department_id).where(Analysis.id == analysis_id)).first()
    if row is None:
        raise not_found("Análisis")
    return row[0], row[1]


def create_analysis(db: Session, ctx: ActorCtx, department_id: str | None, dataset_id: str, name: str,
                    spec: QuerySpec, chart: str, shared: bool) -> tuple[Analysis, Dataset]:
    ds = datasets.get_dataset(db, ctx, department_id, dataset_id)
    analytics.validate(ds, spec)
    a = Analysis(organization_id=ctx.org_id, created_by=ctx.user_id, dataset_id=ds.id, name=name.strip(),
                 spec=spec.model_dump(mode="json"), chart=chart, shared=shared)
    db.add(a)
    db.commit()
    audit.record("analyses.create", "success", ctx.actor(), resource_type="analysis", resource_id=a.id,
                 details={"dataset": ds.id, "shared": shared})
    return a, ds


def update_analysis(db: Session, ctx: ActorCtx, department_id: str | None, analysis_id: str, *,
                    name: str | None, spec: QuerySpec | None, chart: str | None,
                    shared: bool | None) -> tuple[Analysis, Dataset]:
    a, ds = get_analysis(db, ctx, department_id, analysis_id)
    _ensure_edit(ctx, a, "analyses.update", "analysis")
    if spec is not None:
        analytics.validate(ds, spec)
        a.spec = spec.model_dump(mode="json")
    if name:
        a.name = name.strip()
    if chart:
        a.chart = chart
    if shared is not None:
        a.shared = shared
    db.commit()
    audit.record("analyses.update", "success", ctx.actor(), resource_type="analysis", resource_id=a.id,
                 details={"shared": a.shared})
    return a, ds


def delete_analysis(db: Session, ctx: ActorCtx, department_id: str | None, analysis_id: str) -> None:
    a, _ = get_analysis(db, ctx, department_id, analysis_id)
    _ensure_edit(ctx, a, "analyses.delete", "analysis")
    db.delete(a)
    db.commit()
    audit.record("analyses.delete", "success", ctx.actor(), resource_type="analysis", resource_id=analysis_id)


# ---------------------------------------------------------------- indicators

def _check_indicator_columns(ds: Dataset, agg: str, value_column: str | None, date_column: str,
                             granularity: str) -> None:
    cols = datasets.column_map(ds)
    if cols.get(date_column, {}).get("type") != "date":
        raise analytics.InvalidQuery("El indicador necesita una columna de fecha para ordenar los periodos.")
    if agg != "count" and value_column is None:
        raise analytics.InvalidQuery("Elija la columna que se va a medir.")
    analytics.validate(ds, analytics.indicator_spec(agg, value_column, date_column, granularity))


def list_indicators(db: Session, ctx: ActorCtx, department_id: str | None) -> list[tuple[Indicator, Dataset]]:
    q = _visible(Indicator, ctx, department_id).order_by(Indicator.created_at)
    return [(i, d) for i, d in db.execute(q.limit(200)).all()]


def get_indicator(db: Session, ctx: ActorCtx, department_id: str | None,
                  indicator_id: str) -> tuple[Indicator, Dataset]:
    row = db.execute(_visible(Indicator, ctx, department_id).where(Indicator.id == indicator_id)).first()
    if row is None:
        raise not_found("Indicador")
    return row[0], row[1]


def create_indicator(db: Session, ctx: ActorCtx, department_id: str | None, *, dataset_id: str, name: str,
                     agg: str, value_column: str | None, date_column: str, granularity: str,
                     target: Decimal | None, direction: str, unit: str | None,
                     shared: bool) -> tuple[Indicator, Dataset]:
    ds = datasets.get_dataset(db, ctx, department_id, dataset_id)
    if agg == "count":
        value_column = None
    _check_indicator_columns(ds, agg, value_column, date_column, granularity)
    ind = Indicator(organization_id=ctx.org_id, created_by=ctx.user_id, dataset_id=ds.id, name=name.strip(),
                    agg=agg, value_column=value_column, date_column=date_column, granularity=granularity,
                    target=target, direction=direction, unit=(unit or "").strip() or None, shared=shared)
    db.add(ind)
    db.commit()
    audit.record("indicators.create", "success", ctx.actor(), resource_type="indicator", resource_id=ind.id,
                 details={"dataset": ds.id, "shared": shared})
    return ind, ds


def update_indicator(db: Session, ctx: ActorCtx, department_id: str | None, indicator_id: str,
                     fields: dict) -> tuple[Indicator, Dataset]:
    ind, ds = get_indicator(db, ctx, department_id, indicator_id)
    _ensure_edit(ctx, ind, "indicators.update", "indicator")
    for key in ("name", "target", "direction", "unit", "granularity", "shared"):
        if key in fields:
            value = fields[key]
            if key in ("name", "unit") and isinstance(value, str):
                value = value.strip() or None
            if key == "name" and not value:
                continue
            setattr(ind, key, value)
    db.commit()
    audit.record("indicators.update", "success", ctx.actor(), resource_type="indicator", resource_id=ind.id)
    return ind, ds


def delete_indicator(db: Session, ctx: ActorCtx, department_id: str | None, indicator_id: str) -> None:
    ind, _ = get_indicator(db, ctx, department_id, indicator_id)
    _ensure_edit(ctx, ind, "indicators.delete", "indicator")
    db.delete(ind)
    db.commit()
    audit.record("indicators.delete", "success", ctx.actor(), resource_type="indicator", resource_id=indicator_id)


def compute(ind: Indicator, ds: Dataset) -> analytics.IndicatorStats:
    spec = analytics.indicator_spec(ind.agg, ind.value_column, ind.date_column, ind.granularity)
    result = analytics.run(ds, spec)
    points = [(r[0], None if r[1] is None else float(r[1])) for r in reversed(result.rows)]
    target = float(ind.target) if ind.target is not None else None
    return analytics.indicator_stats(points, ind.granularity, target, ind.direction)
