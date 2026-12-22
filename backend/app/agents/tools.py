"""Tools agents can propose to call. Each tool has:

- a closed argument schema (``StrictModel``: unknown fields are rejected, sizes are bounded);
- the user permissions it needs (re-checked against the database on every call);
- a kind: ``read`` runs at once, ``write`` waits for explicit human approval;
- a handler that goes through the same services, access filters and audits as the web app.

There is no tool for SQL, shell, files, internet, e-mail or configuration: an agent cannot
ask for something that does not exist here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Dataset, OrgAiSettings
from app.schemas.analytics import Agg, Chart, ColumnKey, Granularity, QuerySpec
from app.schemas.common import StrictModel
from app.services import analytics, datasets, insights, retrieval
from app.services.organizations import ActorCtx

AGENT_MAX_ROWS = 200


class ToolError(Exception):
    """A problem the model can read and correct (bad column, no access...). Never internal details."""


@dataclass
class ToolEnv:
    db: Session
    ctx: ActorCtx
    department_id: str | None
    policy: OrgAiSettings
    agent_slug: str
    execution_id: str
    delegate: Callable[[str, str], str] | None = None
    delegable: tuple[str, ...] = ()


@dataclass
class ToolResult:
    data: Any                       # what the model receives (JSON-serializable)
    summary: str                    # what the user sees in the timeline
    artifact: dict | None = None
    audit: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ToolDef:
    name: str
    label: str
    description: str
    args: type[BaseModel]
    permissions: tuple[str, ...]
    kind: Literal["read", "write"]
    handler: Callable[[ToolEnv, Any], ToolResult]

    @property
    def needs_approval(self) -> bool:
        return self.kind == "write"


# ---------------------------------------------------------------- helpers

def _allowed_classes(env: ToolEnv) -> list[str]:
    return retrieval.allowed_classifications(env.policy.max_classification)


def _dataset(env: ToolEnv, dataset_id: str) -> Dataset:
    try:
        ds = datasets.get_dataset(env.db, env.ctx, env.department_id, dataset_id)
    except AppError:
        raise ToolError("El conjunto de datos no existe o el usuario no tiene acceso a él.") from None
    if ds.classification not in _allowed_classes(env):
        raise ToolError(f"El conjunto «{ds.title}» está clasificado como {ds.classification} y la organización no "
                        "permite enviar esa clasificación al proveedor de IA.")
    return ds


def _service(fn: Callable[[], Any]) -> Any:
    """Business validation errors go back to the model as readable messages."""
    try:
        return fn()
    except AppError as exc:
        if exc.status >= 500:
            raise
        raise ToolError(exc.message) from None


def _columns(ds: Dataset) -> list[dict]:
    return [{"clave": c["key"], "nombre": c["name"], "tipo": c["type"]} for c in ds.columns]


def _table(ds: Dataset, spec: QuerySpec, result) -> dict:
    return {"conjunto": ds.title, "consulta": analytics.describe(ds, spec),
            "columnas": [c.label for c in result.columns], "filas": result.rows,
            "filas_truncadas": result.truncated}


# ---------------------------------------------------------------- documents

class SearchArgs(StrictModel):
    consulta: str = Field(min_length=2, max_length=300, description="Palabras clave o pregunta.")
    limite: int = Field(default=5, ge=1, le=8)


def _search(env: ToolEnv, a: SearchArgs) -> ToolResult:
    if not env.policy.allow_documents:
        raise ToolError("La organización no permite enviar documentos al proveedor de IA.")
    hits = retrieval.search(env.db, env.ctx, env.department_id, a.consulta, limit=a.limite,
                            max_classification=env.policy.max_classification)
    data = [{"ref": f"{h.document_id}:{h.chunk_id}", "documento": h.title, "pagina": h.page,
             "texto": h.text[:1500]} for h in hits]
    titles = sorted({h.title for h in hits})
    summary = (f"{len(hits)} fragmento(s) de: " + ", ".join(titles[:5])) if hits else "Sin resultados"
    return ToolResult(data=data or "No se encontraron fragmentos.", summary=summary,
                      audit={"hits": len(hits)})


# ---------------------------------------------------------------- data

class NoArgs(StrictModel):
    pass


def _list_datasets(env: ToolEnv, _: NoArgs) -> ToolResult:
    allowed = _allowed_classes(env)
    items = [d for d in env.db.scalars(datasets.visible_datasets(env.ctx, env.department_id)
                                       .order_by(Dataset.created_at.desc()).limit(100))
             if d.classification in allowed]
    data = [{"id": d.id, "titulo": d.title, "descripcion": d.description, "filas": d.row_count,
             "clasificacion": d.classification, "columnas": _columns(d)} for d in items]
    return ToolResult(data=data or "No hay conjuntos de datos disponibles.", summary=f"{len(items)} conjunto(s)")


class QueryArgs(StrictModel):
    conjunto_id: str = Field(max_length=36)
    consulta: QuerySpec


def _query(env: ToolEnv, a: QueryArgs) -> ToolResult:
    ds = _dataset(env, a.conjunto_id)
    spec = a.consulta.model_copy(update={"limit": min(a.consulta.limit, AGENT_MAX_ROWS)})
    result = _service(lambda: analytics.run(ds, spec, env.ctx))
    return ToolResult(data=_table(ds, spec, result),
                      summary=f"{ds.title}: " + "; ".join(analytics.describe(ds, spec)) + f" → {len(result.rows)} fila(s)",
                      audit={"dataset": ds.id, "rows": len(result.rows)})


def _indicators(env: ToolEnv, _: NoArgs) -> ToolResult:
    allowed = _allowed_classes(env)
    out = []
    for ind, ds in insights.list_indicators(env.db, env.ctx, env.department_id):
        if ds.classification not in allowed:
            continue
        st = insights.compute(ind, ds)
        out.append({
            "nombre": ind.name, "conjunto": ds.title, "unidad": ind.unit, "periodicidad": ind.granularity,
            "ultimo": st.latest.model_dump() if st.latest else None,
            "anterior": st.previous.model_dump() if st.previous else None,
            "variacion_pct": st.change_pct, "periodo_en_curso": st.partial_period,
            "tendencia": st.trend, "tendencia_pct": st.trend_pct,
            "meta": float(ind.target) if ind.target is not None else None, "sentido_meta": ind.direction,
            "estado_meta": st.target_status,
            "periodos_atipicos": [p.period for p in st.series if p.anomaly],
            "serie": [[p.period, p.value] for p in st.series[-24:]],
        })
    return ToolResult(data=out or "No hay indicadores disponibles.", summary=f"{len(out)} indicador(es)")


class ReportArgs(StrictModel):
    conjunto_id: str = Field(max_length=36)
    titulo: str = Field(min_length=1, max_length=200)
    consulta: QuerySpec
    grafico: Chart = "bar"


def _report(env: ToolEnv, a: ReportArgs) -> ToolResult:
    ds = _dataset(env, a.conjunto_id)
    result = _service(lambda: analytics.run(ds, a.consulta, env.ctx))
    # The PDF is generated when the user downloads it, with their permissions at that moment.
    artifact = {"type": "report_pdf", "dataset_id": ds.id, "title": a.titulo.strip(),
                "spec": a.consulta.model_dump(mode="json"), "chart": a.grafico}
    return ToolResult(data={"informe": a.titulo, "filas": len(result.rows),
                            "nota": "PDF disponible para el usuario en la ejecución."},
                      summary=f"Informe PDF «{a.titulo.strip()}» ({len(result.rows)} filas)", artifact=artifact,
                      audit={"dataset": ds.id})


# ---------------------------------------------------------------- writes (human approval)

class SaveAnalysisArgs(StrictModel):
    conjunto_id: str = Field(max_length=36)
    nombre: str = Field(min_length=1, max_length=200)
    consulta: QuerySpec
    grafico: Chart = "table"
    compartir: bool = Field(default=False, description="Si se comparte con quienes ven el conjunto.")


def _save_analysis(env: ToolEnv, a: SaveAnalysisArgs) -> ToolResult:
    ds = _dataset(env, a.conjunto_id)
    item, _ = _service(lambda: insights.create_analysis(env.db, env.ctx, env.department_id, ds.id, a.nombre,
                                                        a.consulta, a.grafico, a.compartir))
    return ToolResult(data={"analisis_id": item.id, "nombre": item.name, "compartido": item.shared},
                      summary=f"Análisis «{item.name}» guardado", audit={"analysis": item.id})


class CreateIndicatorArgs(StrictModel):
    conjunto_id: str = Field(max_length=36)
    nombre: str = Field(min_length=1, max_length=200)
    agregacion: Agg
    columna_valor: ColumnKey | None = None
    columna_fecha: ColumnKey
    periodicidad: Granularity = "month"
    meta: Decimal | None = Field(default=None, max_digits=20, decimal_places=4)
    sentido: Literal["up", "down"] = "up"
    unidad: str | None = Field(default=None, max_length=20)
    compartir: bool = False


def _create_indicator(env: ToolEnv, a: CreateIndicatorArgs) -> ToolResult:
    ds = _dataset(env, a.conjunto_id)
    ind, _ = _service(lambda: insights.create_indicator(
        env.db, env.ctx, env.department_id, dataset_id=ds.id, name=a.nombre, agg=a.agregacion,
        value_column=a.columna_valor, date_column=a.columna_fecha, granularity=a.periodicidad, target=a.meta,
        direction=a.sentido, unit=a.unidad, shared=a.compartir))
    return ToolResult(data={"indicador_id": ind.id, "nombre": ind.name},
                      summary=f"Indicador «{ind.name}» creado", audit={"indicator": ind.id})


# ---------------------------------------------------------------- delegation (supervisor only)

class DelegateArgs(StrictModel):
    agente: Literal["documental", "financiero", "datos", "procesos", "riesgos", "investigador", "informes"]
    tarea: str = Field(min_length=5, max_length=2000)


def _delegate(env: ToolEnv, a: DelegateArgs) -> ToolResult:
    if env.delegate is None or a.agente not in env.delegable:
        raise ToolError(f"El agente «{a.agente}» no está disponible para delegar en esta organización.")
    answer = env.delegate(a.agente, a.tarea)
    return ToolResult(data={"agente": a.agente, "respuesta": answer}, summary=f"Respondió el agente {a.agente}")


# ---------------------------------------------------------------- registry

_COLUMNS_HINT = ("Las columnas se indican con su clave (c0, c1…) tal como la devuelve listar_conjuntos_datos. "
                 "Agregaciones: sum, avg, count, min, max, count_distinct. Las agrupaciones por fecha admiten "
                 "granularidad day, week, month, quarter o year.")

TOOLS: dict[str, ToolDef] = {t.name: t for t in (
    ToolDef("buscar_documentos", "Buscar en documentos",
            "Busca fragmentos en los documentos internos a los que el usuario tiene acceso. Devuelve el texto, el "
            "documento y la página.", SearchArgs, ("ai:use",), "read", _search),
    ToolDef("listar_conjuntos_datos", "Listar conjuntos de datos",
            "Lista los conjuntos de datos disponibles con sus columnas (clave, nombre y tipo).",
            NoArgs, ("analytics:use",), "read", _list_datasets),
    ToolDef("consultar_datos", "Consultar datos",
            "Ejecuta una consulta validada de solo lectura sobre un conjunto de datos (nunca SQL). Máximo "
            f"{AGENT_MAX_ROWS} filas. " + _COLUMNS_HINT, QueryArgs, ("analytics:use",), "read", _query),
    ToolDef("consultar_indicadores", "Consultar indicadores",
            "Devuelve los indicadores (KPI) visibles con su último valor, variación, tendencia, meta y periodos "
            "atípicos, calculados sobre los datos reales.", NoArgs, ("analytics:use",), "read", _indicators),
    ToolDef("generar_informe_pdf", "Generar informe PDF",
            "Prepara un informe PDF con gráfico y tabla a partir de una consulta. " + _COLUMNS_HINT,
            ReportArgs, ("analytics:use",), "read", _report),
    ToolDef("guardar_analisis", "Guardar análisis",
            "Propone guardar una consulta como análisis. Requiere la aprobación del usuario antes de ejecutarse.",
            SaveAnalysisArgs, ("analytics:use",), "write", _save_analysis),
    ToolDef("crear_indicador", "Crear indicador",
            "Propone crear un indicador (KPI) sobre una columna de fecha. Requiere la aprobación del usuario.",
            CreateIndicatorArgs, ("analytics:use",), "write", _create_indicator),
    ToolDef("delegar_tarea", "Delegar en otro agente",
            "Encarga una subtarea concreta a un agente especializado y devuelve su respuesta. Los subagentes solo "
            "pueden leer.", DelegateArgs, ("agents:use",), "read", _delegate),
)}


def schema_for(tool: ToolDef) -> dict:
    schema = tool.args.model_json_schema()
    schema.pop("title", None)
    return schema
