"""Report center (phase 9): one place for the reports a person can produce or download.

The risk report gathers, with the current permissions of whoever generates it:
- indicators that miss their target or show atypical values (analytics, computed figures);
- risks confirmed by a person in meetings the person can see (never unconfirmed AI proposals);
- overdue commitments from those meetings.
It states facts and their source; it does not interpret, prioritize or recommend.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import runtime
from app.agents.catalog import AGENTS
from app.models import AgentExecution, AgentStep, Meeting, MeetingItem
from app.services import audit, insights, meetings
from app.services.organizations import ActorCtx
from app.services.reports import CRITICAL, INK, INK_2, ReportMeta, _closing_note, _Pdf, fmt_number, \
    highest_classification

MAX_ITEMS = 200


def agent_reports(db: Session, ctx: ActorCtx) -> list[dict[str, Any]]:
    """PDF reports prepared by this person's agents (an execution is only ever its launcher's)."""
    rows = db.execute(select(AgentStep, AgentExecution)
                      .join(AgentExecution, AgentExecution.id == AgentStep.execution_id)
                      .where(AgentExecution.organization_id == ctx.org_id, AgentExecution.user_id == ctx.user_id,
                             AgentStep.tool == "generar_informe_pdf", AgentStep.status == "ok")
                      .order_by(AgentStep.created_at.desc()).limit(100))
    out = []
    for step, ex in rows:
        artifact = (runtime.dec(ex, "step", step.detail_enc) or {}).get("artifact") or {}
        if artifact.get("type") != "report_pdf":
            continue
        out.append({"execution_id": ex.parent_id or ex.id, "step_id": step.id, "title": artifact.get("title") or "Informe",
                    "agent": AGENTS[ex.agent_slug].name if ex.agent_slug in AGENTS else ex.agent_slug,
                    "created_at": step.created_at})
    return out


def _indicator_risks(db: Session, ctx: ActorCtx, department_id: str | None) -> tuple[list[dict[str, Any]], list[str]]:
    out, classes = [], []
    for ind, ds in insights.list_indicators(db, ctx, department_id):
        st = insights.compute(ind, ds)
        anomalies = [p.period for p in st.series if p.anomaly]
        missed = ind.target is not None and st.target_status not in (None, "met")
        if not (missed or anomalies):
            continue
        classes.append(ds.classification)
        facts = []
        if missed:
            sense = "mínimo" if ind.direction == "up" else "máximo"
            facts.append(f"Meta ({sense}) {fmt_number(float(ind.target), ind.unit)} no cumplida: último valor "
                         f"{fmt_number(st.latest.value if st.latest else None, ind.unit)}"
                         + (f" ({st.latest.period})" if st.latest else ""))
        if anomalies:
            facts.append("Valores atípicos en: " + ", ".join(anomalies[-6:]))
        out.append({"name": ind.name, "source": ds.title, "facts": facts})
    return out, classes


def _meeting_risks(db: Session, ctx: ActorCtx) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    visible = meetings.visible_query(ctx).with_only_columns(Meeting.id)
    rows = db.execute(select(MeetingItem, Meeting).join(Meeting, Meeting.id == MeetingItem.meeting_id)
                      .where(MeetingItem.organization_id == ctx.org_id, MeetingItem.meeting_id.in_(visible),
                             MeetingItem.kind == "riesgo", MeetingItem.review == "confirmado")
                      .order_by(Meeting.created_at.desc()).limit(MAX_ITEMS))
    risks, classes = [], []
    for it, m in rows:
        classes.append(m.classification)
        risks.append({"text": meetings.dec(m, "item", it.text_enc) or "", "meeting": meetings.title_of(m),
                      "date": (m.started_at or m.scheduled_at or m.created_at).date().isoformat()})
    overdue = []
    for it, m in meetings.commitments(db, ctx, status="vencido")[:MAX_ITEMS]:
        classes.append(m.classification)
        overdue.append({"text": meetings.dec(m, "item", it.text_enc) or "", "meeting": meetings.title_of(m),
                        "responsible": meetings.dec(m, "responsible", it.responsible_enc) or "Sin responsable",
                        "due": it.due_date.isoformat() if it.due_date else "",
                        "days": (date.today() - it.due_date).days if it.due_date else 0})
    return risks, overdue, classes


def risk_report(db: Session, ctx: ActorCtx, department_id: str | None, org_name: str, author: str,
                *, can_analytics: bool, can_meetings: bool) -> bytes:
    indicators, c1 = _indicator_risks(db, ctx, department_id) if can_analytics else ([], [])
    risks, overdue, c2 = _meeting_risks(db, ctx) if can_meetings else ([], [], [])
    classification = highest_classification(["interno", *c1, *c2])
    meta = ReportMeta(title="Reporte de riesgos", organization=org_name, generated_by=author,
                      classification=classification, source="Indicadores, reuniones y compromisos visibles para "
                      "quien genera el reporte", details=[])
    pdf = _Pdf(meta)
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.title_block(f"{len(indicators)} indicador(es) en alerta · {len(risks)} riesgo(s) de reuniones · "
                    f"{len(overdue)} compromiso(s) vencido(s)")

    def heading(text: str) -> None:
        if pdf.get_y() > 250:
            pdf.add_page()
        pdf.ln(2)
        pdf.set_font(pdf.family, "B", 12)
        pdf.set_text_color(*INK)
        pdf.multi_cell(0, 7, pdf.t(text))

    def empty(text: str) -> None:
        pdf.set_font(pdf.family, "", 9)
        pdf.set_text_color(*INK_2)
        pdf.multi_cell(0, 5, pdf.t(text))

    heading("Indicadores fuera de meta o con valores atípicos")
    if not can_analytics:
        empty("Sin permiso de análisis: sección no incluida.")
    elif not indicators:
        empty("Ningún indicador visible está fuera de meta ni tiene valores atípicos.")
    for i in indicators:
        pdf.set_font(pdf.family, "B", 9.5)
        pdf.set_text_color(*INK)
        pdf.multi_cell(0, 5, pdf.t(f"{i['name']}  ·  {i['source']}"))
        pdf.set_font(pdf.family, "", 8.5)
        for f in i["facts"]:
            pdf.set_text_color(*(CRITICAL if f.startswith("Meta") else INK))
            pdf.multi_cell(0, 4.6, pdf.t(f"• {f}"))
        pdf.ln(1)

    heading("Riesgos registrados en reuniones")
    if not can_meetings:
        empty("Sin permiso de reuniones: sección no incluida.")
    elif not risks:
        empty("No hay riesgos confirmados en las reuniones visibles.")
    for r in risks:
        pdf.set_font(pdf.family, "", 9)
        pdf.set_text_color(*INK)
        pdf.multi_cell(0, 5, pdf.t(f"• {r['text']}"))
        pdf.set_font(pdf.family, "", 7.5)
        pdf.set_text_color(*INK_2)
        pdf.multi_cell(0, 4, pdf.t(f"   {r['meeting']} · {r['date']}"))

    heading("Compromisos vencidos")
    if not can_meetings:
        empty("Sin permiso de reuniones: sección no incluida.")
    elif not overdue:
        empty("No hay compromisos vencidos en las reuniones visibles.")
    else:
        pdf.set_font(pdf.family, "", 8)
        pdf.set_text_color(*INK)
        with pdf.table(col_widths=(80, 40, 22, 18, 20), line_height=4.6, borders_layout="HORIZONTAL_LINES",
                       cell_fill_mode="NONE") as table:
            table.row([pdf.t(h) for h in ("Compromiso", "Responsable", "Fecha", "Días", "Reunión")])
            for o in sorted(overdue, key=lambda x: -x["days"]):
                table.row([pdf.t(v) for v in (o["text"], o["responsible"], o["due"], str(o["days"]),
                                              o["meeting"])])
    pdf.ln(3)
    pdf.set_font(pdf.family, "", 7)
    pdf.set_text_color(*INK_2)
    pdf.multi_cell(0, 4, pdf.t("Solo incluye riesgos y compromisos confirmados por una persona; las propuestas de IA "
                               "sin revisar no aparecen."))
    _closing_note(pdf)
    audit.record("reports.export", "success", ctx.actor(), resource_type="report", resource_id="risks",
                 details={"format": "pdf", "classification": classification, "indicators": len(indicators),
                          "risks": len(risks), "overdue": len(overdue)})
    return bytes(pdf.output())
