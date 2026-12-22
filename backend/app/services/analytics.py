"""Analytics engine (phase 4): validated query specs -> parameterized SQL -> read-only execution.

Why this is not "arbitrary SQL":
- Input is a ``QuerySpec`` (closed schema). There is no field that takes SQL, a table name, a
  function name or an operator: aggregates, operators and granularities are fixed enums.
- Column references are generated keys (``c0``...) checked against the dataset's own columns
  and their types; values travel as bound parameters. JSON paths are built from those keys only.
- Every query is pinned to one dataset AND its organization, after the caller has proven
  access to that dataset with the same rules as the rest of the app.
- Execution uses the ``corpus_reader`` MySQL account (SELECT-only grants), on a session set to
  READ ONLY with ``max_execution_time``; results are capped.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache
from statistics import median

from sqlalchemy import Date, Engine, Numeric, cast, event, func, literal_column, or_, select
from sqlalchemy.exc import OperationalError

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import limiter
from app.db.session import make_engine
from app.models import Dataset, DatasetRow
from app.schemas.analytics import (Filter, GroupBy, Measure, QueryResult, QuerySpec, ResultColumn, SeriesPoint,
                                   Sort)
from app.services.organizations import ActorCtx

AGG_LABEL = {"sum": "Suma", "avg": "Promedio", "count": "Conteo", "min": "Mínimo", "max": "Máximo",
             "count_distinct": "Valores distintos"}
GRAN_LABEL = {"day": "día", "week": "semana", "month": "mes", "quarter": "trimestre", "year": "año"}


class InvalidQuery(AppError):
    def __init__(self, message: str):
        super().__init__(422, "invalid_query", message)


# ---------------------------------------------------------------- read-only engine

def _session_guards(dbapi_conn, _record) -> None:
    cur = dbapi_conn.cursor()
    try:
        cur.execute("SET SESSION TRANSACTION READ ONLY")
        cur.execute("SET SESSION max_execution_time = %s", (int(get_settings().analytics_query_timeout_ms),))
    finally:
        cur.close()


@lru_cache
def get_reader_engine() -> Engine:
    engine = make_engine("reader")
    event.listen(engine, "connect", _session_guards)
    return engine


# ---------------------------------------------------------------- validation

def _col(ds: Dataset, key: str | None, what: str) -> dict:
    cols = {c["key"]: c for c in ds.columns}
    if key is None or key not in cols:
        raise InvalidQuery(f"{what}: la columna no existe en este conjunto de datos.")
    return cols[key]


def validate(ds: Dataset, spec: QuerySpec) -> None:
    for m in spec.measures:
        if m.agg == "count" and m.column is None:
            continue
        col = _col(ds, m.column, AGG_LABEL[m.agg])
        if m.agg in ("sum", "avg") and col["type"] != "number":
            raise InvalidQuery(f"{AGG_LABEL[m.agg]} solo se puede calcular sobre columnas numéricas ({col['name']}).")
        if m.agg in ("min", "max") and col["type"] == "text":
            raise InvalidQuery(f"{AGG_LABEL[m.agg]} necesita una columna numérica o de fecha ({col['name']}).")
    for g in spec.group_by:
        col = _col(ds, g.column, "Agrupar")
        if g.granularity and col["type"] != "date":
            raise InvalidQuery(f"Solo las columnas de fecha se agrupan por periodo ({col['name']}).")
    for f in spec.filters:
        _validate_filter(_col(ds, f.column, "Filtro"), f)
    if spec.sort:
        size = len(spec.group_by) if spec.sort.by == "group" else len(spec.measures)
        if spec.sort.index >= size:
            raise InvalidQuery("El orden hace referencia a una columna que no está en la consulta.")


def _validate_filter(col: dict, f: Filter) -> None:
    if f.op in ("empty", "not_empty"):
        return
    values = f.value if isinstance(f.value, list) else [f.value]
    if col["type"] == "number":
        if f.op == "contains":
            raise InvalidQuery(f"'Contiene' solo aplica a columnas de texto ({col['name']}).")
        for v in values:
            try:
                Decimal(str(v))
            except Exception:
                raise InvalidQuery(f"El filtro de {col['name']} necesita números.") from None
    elif col["type"] == "date":
        if f.op == "contains":
            raise InvalidQuery(f"'Contiene' solo aplica a columnas de texto ({col['name']}).")
        for v in values:
            try:
                date.fromisoformat(str(v))
            except ValueError:
                raise InvalidQuery(f"El filtro de {col['name']} necesita fechas con formato AAAA-MM-DD.") from None
    elif f.op in ("gt", "gte", "lt", "lte", "between"):
        raise InvalidQuery(f"Las comparaciones de mayor o menor no aplican a texto ({col['name']}).")


# ---------------------------------------------------------------- compilation

def _raw(key: str):
    return func.json_extract(DatasetRow.data, f'$."{key}"')  # key is ^c\d{1,3}$, value bound as a parameter


def _text(key: str):
    return func.json_unquote(_raw(key))


def _num(key: str):
    return cast(_raw(key), Numeric(38, 6))


def _group_expr(g: GroupBy, col: dict):
    if col["type"] == "number":
        return _num(g.column)
    t = _text(g.column)
    match g.granularity:
        case "month":
            return func.left(t, 7)
        case "year":
            return func.left(t, 4)
        case "quarter":
            return func.concat(func.left(t, 4), "-T", func.quarter(cast(t, Date)))
        case "week":
            return func.date_format(cast(t, Date), "%x-S%v")
        case _:
            return func.left(t, 10) if col["type"] == "date" else t


def _measure_expr(m: Measure, col: dict | None):
    if m.agg == "count":
        return func.count() if m.column is None else func.count(_raw(m.column))
    if m.agg == "count_distinct":
        return func.count(func.distinct(_text(m.column)))
    target = _num(m.column) if col and col["type"] == "number" else _text(m.column)
    return {"sum": func.sum, "avg": func.avg, "min": func.min, "max": func.max}[m.agg](target)


def _filter_expr(f: Filter, col: dict):
    if f.op == "empty":
        return _raw(f.column).is_(None)
    if f.op == "not_empty":
        return _raw(f.column).is_not(None)
    if col["type"] == "number":
        expr, conv = _num(f.column), lambda v: Decimal(str(v))
    else:  # text and ISO dates compare as strings
        expr, conv = _text(f.column), str
    values = f.value if isinstance(f.value, list) else [f.value]
    vals = [conv(v) for v in values]
    match f.op:
        case "eq":
            return expr == vals[0]
        case "ne":
            return or_(expr != vals[0], expr.is_(None))
        case "gt":
            return expr > vals[0]
        case "gte":
            return expr >= vals[0]
        case "lt":
            return expr < vals[0]
        case "lte":
            return expr <= vals[0]
        case "between":
            return expr.between(min(vals), max(vals))
        case "in":
            return expr.in_(vals)
        case "contains":
            return func.lower(expr).contains(str(vals[0]).lower(), autoescape=True)
    raise InvalidQuery("Operador de filtro no válido.")


def measure_label(ds: Dataset, m: Measure) -> str:
    if m.agg == "count" and m.column is None:
        return "Número de filas"
    name = next((c["name"] for c in ds.columns if c["key"] == m.column), m.column)
    return f"{AGG_LABEL[m.agg]} de {name}"


def group_label(ds: Dataset, g: GroupBy) -> str:
    name = next((c["name"] for c in ds.columns if c["key"] == g.column), g.column)
    return f"{name} ({GRAN_LABEL[g.granularity]})" if g.granularity else name


OP_LABEL = {"eq": "es igual a", "ne": "es distinto de", "gt": "es mayor que", "gte": "es mayor o igual a",
            "lt": "es menor que", "lte": "es menor o igual a", "contains": "contiene", "in": "es uno de",
            "between": "está entre", "empty": "está vacío", "not_empty": "no está vacío"}


def describe(ds: Dataset, spec: QuerySpec) -> list[str]:
    """Human-readable conditions, printed on every report so readers know what was included."""
    cols = {c["key"]: c["name"] for c in ds.columns}
    lines = []
    for f in spec.filters:
        if f.op in ("empty", "not_empty"):
            lines.append(f"Filtro: {cols.get(f.column, f.column)} {OP_LABEL[f.op]}")
            continue
        vals = f.value if isinstance(f.value, list) else [f.value]
        joined = " y ".join(map(str, vals)) if f.op == "between" else ", ".join(map(str, vals))
        lines.append(f"Filtro: {cols.get(f.column, f.column)} {OP_LABEL[f.op]} {joined}")
    if not spec.filters:
        lines.append("Sin filtros: incluye todas las filas.")
    return lines


def compile_query(ds: Dataset, spec: QuerySpec):
    cols = {c["key"]: c for c in ds.columns}
    selected = [_group_expr(g, cols[g.column]).label(f"g{i}") for i, g in enumerate(spec.group_by)]
    selected += [_measure_expr(m, cols.get(m.column)).label(f"m{i}") for i, m in enumerate(spec.measures)]
    stmt = (select(*selected).select_from(DatasetRow)
            .where(DatasetRow.organization_id == ds.organization_id, DatasetRow.dataset_id == ds.id,
                   *[_filter_expr(f, cols[f.column]) for f in spec.filters]))
    if spec.group_by:
        # Constant aliases defined above (never user input).
        stmt = stmt.group_by(*[literal_column(f"g{i}") for i in range(len(spec.group_by))])
    sort = spec.sort
    if sort is None and spec.group_by:
        first = cols[spec.group_by[0].column]
        sort_col, direction = ("g0", "asc") if first["type"] == "date" else ("m0", "desc")
    elif sort is not None:
        sort_col, direction = f"{'g' if sort.by == 'group' else 'm'}{sort.index}", sort.dir
    else:
        sort_col = None
    if sort_col:
        c = literal_column(sort_col)
        stmt = stmt.order_by(c.asc() if direction == "asc" else c.desc())
    return stmt.limit(spec.limit + 1)


# ---------------------------------------------------------------- execution

def _plain(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() and abs(v) < 2**53 else round(float(v), 6)
    if isinstance(v, float):
        return round(v, 6)
    return v


def run(ds: Dataset, spec: QuerySpec, ctx: ActorCtx | None = None) -> QueryResult:
    """``ds`` must come from ``datasets.get_dataset`` (access already checked)."""
    s = get_settings()
    if ctx is not None and not limiter.hit(f"analytics:{ctx.user_id}", s.analytics_user_queries,
                                           s.analytics_user_window_seconds):
        raise AppError(429, "rate_limited", "Ha ejecutado demasiadas consultas. Espere un momento.")
    validate(ds, spec)
    stmt = compile_query(ds, spec)
    try:
        with get_reader_engine().connect() as conn:
            rows = conn.execute(stmt).all()
    except OperationalError as exc:
        if getattr(exc.orig, "args", [None])[0] == 3024:
            raise AppError(422, "query_timeout", "La consulta tardó demasiado. Agregue filtros o agrupe "
                                                 "por un periodo más amplio.") from None
        raise
    cols = {c["key"]: c for c in ds.columns}
    columns = [ResultColumn(key=f"g{i}", label=group_label(ds, g), kind="group",
                            type="text" if g.granularity else cols[g.column]["type"])
               for i, g in enumerate(spec.group_by)]
    columns += [ResultColumn(key=f"m{i}", label=measure_label(ds, m), kind="measure",
                             type="date" if m.agg in ("min", "max") and cols.get(m.column, {}).get("type") == "date"
                             else "number") for i, m in enumerate(spec.measures)]
    truncated = len(rows) > spec.limit
    return QueryResult(columns=columns, rows=[[_plain(v) for v in r] for r in rows[:spec.limit]],
                       truncated=truncated)


# ---------------------------------------------------------------- indicators (computed, never invented)

@dataclass
class IndicatorStats:
    series: list[SeriesPoint]
    latest: SeriesPoint | None
    previous: SeriesPoint | None
    change_pct: float | None
    partial_period: bool
    trend: str | None
    trend_pct: float | None
    target_status: str | None
    anomalies: int


def current_period(granularity: str, today: date | None = None) -> str:
    d = today or date.today()
    match granularity:
        case "day":
            return d.isoformat()
        case "week":
            y, w, _ = d.isocalendar()
            return f"{y}-S{w:02d}"
        case "month":
            return d.isoformat()[:7]
        case "quarter":
            return f"{d.year}-T{(d.month - 1) // 3 + 1}"
    return str(d.year)


ANOMALY_Z = 3.5  # Iglewicz & Hoaglin modified z-score threshold


def _mark_anomalies(series: list[SeriesPoint]) -> None:
    """Modified z-score with the median absolute deviation (robust to the outliers it looks for)."""
    values = [p.value for p in series if p.value is not None]
    if len(values) < 6:
        return
    med = median(values)
    mad = median(abs(v - med) for v in values)
    if mad == 0:
        return
    for p in series:
        if p.value is not None:
            p.zscore = round(0.6745 * (p.value - med) / mad, 2)
            p.anomaly = abs(p.zscore) > ANOMALY_Z


def _trend(values: list[float]) -> tuple[str | None, float | None]:
    """Least-squares slope per period as a % of the mean; |slope| < 1 % counts as flat."""
    n = len(values)
    if n < 3:
        return None, None
    mean_x, mean_y = (n - 1) / 2, sum(values) / n
    if mean_y == 0:
        return None, None
    slope = sum((i - mean_x) * (y - mean_y) for i, y in enumerate(values)) / sum((i - mean_x) ** 2 for i in range(n))
    pct = round(slope / abs(mean_y) * 100, 2)
    if abs(pct) < 1:
        return "flat", pct
    return ("up" if pct > 0 else "down"), pct


def indicator_stats(points: list[tuple[str, float | None]], granularity: str, target: float | None,
                    direction: str, today: date | None = None) -> IndicatorStats:
    series = [SeriesPoint(period=p, value=v) for p, v in points if p is not None]
    _mark_anomalies(series)
    partial = bool(series) and series[-1].period == current_period(granularity, today)
    latest = series[-1] if series else None
    previous = series[-2] if len(series) >= 2 else None
    change = None
    if latest and previous and latest.value is not None and previous.value not in (None, 0):
        change = round((latest.value - previous.value) / abs(previous.value) * 100, 2)
    # Trend over the last 12 complete periods (the current, partial one would bias it).
    complete = [p.value for p in (series[:-1] if partial else series) if p.value is not None][-12:]
    trend, trend_pct = _trend(complete)
    status = None
    if target is not None and latest and latest.value is not None:
        met = latest.value >= target if direction == "up" else latest.value <= target
        status = "met" if met else "not_met"
    return IndicatorStats(series=series, latest=latest, previous=previous, change_pct=change,
                          partial_period=partial, trend=trend, trend_pct=trend_pct, target_status=status,
                          anomalies=sum(1 for p in series if p.anomaly))


def indicator_spec(agg: str, value_column: str | None, date_column: str, granularity: str) -> QuerySpec:
    """Most recent 1000 periods (newest first; callers reverse to chronological order)."""
    return QuerySpec(measures=[Measure(agg=agg, column=value_column)],
                     group_by=[GroupBy(column=date_column, granularity=granularity)],
                     filters=[Filter(column=date_column, op="not_empty")],
                     sort=Sort(by="group", index=0, dir="desc"), limit=1000)
