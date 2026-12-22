"""Meeting reports (MeetingReportService): minutes, executive report, detailed report, formal record,
commitments, decisions follow-up, risks, board summary and per-department summary.

A report is a snapshot taken when it is generated (stored encrypted) and exported to PDF, DOCX or
XLSX on demand. Every statement carries where it comes from:
- items registered by a person, AI proposals a person confirmed, and (detailed report only)
  AI proposals nobody confirmed yet, each labelled;
- narrative sections written by a person, or AI interpretation (revised or not);
- missing information is written as such ("Sin responsable", "Sin fecha"), never filled in.
"""

from __future__ import annotations

import io
import json
from datetime import datetime
from typing import Any

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_field, encrypt_field
from app.core.errors import AppError
from app.core.security import utcnow
from app.meetings.analysis import mmss
from app.models import Meeting, MeetingReport, MeetingSegment, Organization, User
from app.services import audit
from app.services import meetings as svc
from app.services.organizations import ActorCtx
from app.services.reports import CLASSIFICATION_LABEL, INK, INK_2, ReportMeta, _Pdf, safe_cell

TEMPLATES: dict[str, tuple[str, tuple[str, ...]]] = {
    "minuta": ("Minuta formal", ("meta", "participants", "objective", "topics", "decisions", "commitments",
                                 "next_steps")),
    "ejecutivo": ("Informe ejecutivo", ("meta", "summary", "decisions", "commitments", "risks", "next_steps")),
    "detallado": ("Informe detallado", ("meta", "participants", "objective", "summary", "topics", "development",
                                        "decisions", "commitments", "risks", "pending", "questions", "next_steps",
                                        "conclusions", "references", "proposals")),
    "acta": ("Acta de reunión", ("meta", "participants", "objective", "development", "decisions", "commitments",
                                 "conclusions", "references")),
    "compromisos": ("Lista de compromisos", ("meta", "commitments")),
    "decisiones": ("Seguimiento de decisiones", ("meta", "decisions", "pending")),
    "riesgos": ("Informe de riesgos", ("meta", "risks", "pending", "questions")),
    "direccion": ("Resumen para dirección", ("meta", "summary", "decisions", "risks", "commitments")),
    "departamento": ("Resumen por departamento", ("meta", "by_department")),
}
SECTION_TITLES = {"objective": "Objetivo", "summary": "Resumen ejecutivo", "development": "Desarrollo de la conversación",
                  "conclusions": "Conclusiones", "next_steps": "Próximos pasos"}
SOURCE_NOTE = {"ia": "Interpretación de IA, sin revisar por una persona.", "ia_revisada": "Redactado con IA y revisado.",
               "manual": None}
MODALITY = {"presencial": "Presencial", "virtual": "Virtual", "grabacion": "Grabación importada",
            "transcripcion": "Transcripción importada"}
PLATFORM = {"teams": "Microsoft Teams", "meet": "Google Meet", "zoom": "Zoom", "otra": "Otra plataforma"}
STATE = {"acordada": "Acordada", "propuesta": "Propuesta (sin acuerdo)", "pendiente": "Pendiente de decidir"}
STATUS = {"pendiente": "Pendiente", "en_curso": "En curso", "completado": "Completado", "cancelado": "Cancelado"}


def _origin(origin: str, review: str) -> str:
    if origin == "manual":
        return "Registrado por una persona"
    return "Propuesta de IA confirmada" if review == "confirmado" else "Propuesta de IA sin confirmar"


def _aad(r: MeetingReport) -> str:
    return f"meeting-report:{r.organization_id}:{r.meeting_id}:{r.id}"


def _fmt_dt(d: datetime | None) -> str | None:
    return d.strftime("%Y-%m-%d %H:%M UTC") if d else None


def _duration(seconds: int | None) -> str | None:
    if not seconds:
        return None
    h, rem = divmod(seconds, 3600)
    return f"{h} h {rem // 60} min" if h else f"{rem // 60} min {rem % 60} s"


# ---------------------------------------------------------------- snapshot

def snapshot(db: Session, ctx: ActorCtx, m: Meeting, template: str) -> dict[str, Any]:
    title, include = TEMPLATES[template]
    with_proposals = "proposals" in include
    seg_start = dict(db.execute(select(MeetingSegment.id, MeetingSegment.start_ms)
                                .where(MeetingSegment.meeting_id == m.id)).all())
    user = db.get(User, ctx.user_id)
    org = db.get(Organization, ctx.org_id)

    def entry(it) -> dict[str, Any]:
        return {"text": svc.dec(m, "item", it.text_enc), "detail": svc.dec(m, "item-detail", it.detail_enc),
                "origin": _origin(it.origin, it.review), "confirmed": it.review == "confirmado",
                "refs": [mmss(seg_start[i]) for i in it.evidence if i in seg_start],
                "quote": svc.dec(m, "evidence", it.evidence_enc)}

    kinds: dict[str, list[dict[str, Any]]] = {k: [] for k in ("tema", "decision", "compromiso", "riesgo", "pregunta")}
    proposals: list[dict[str, Any]] = []
    responsible_ids = set()
    for it in svc.items(db, m):
        if it.review == "descartado":
            continue
        e = entry(it)
        if it.kind == "decision":
            e["state"] = STATE[it.decision_state or "acordada"]
            e["state_key"] = it.decision_state or "acordada"
        if it.kind == "compromiso":
            e.update(responsible=svc.dec(m, "responsible", it.responsible_enc),
                     responsible_user_id=it.responsible_user_id, due=it.due_date.isoformat() if it.due_date else None,
                     status=STATUS.get(it.status or "pendiente"))
            if it.responsible_user_id:
                responsible_ids.add(it.responsible_user_id)
        if it.review == "confirmado":
            kinds[it.kind].append(e)
        elif with_proposals:
            proposals.append({**e, "kind": it.kind})
    depts = svc.department_names(db, responsible_ids, m.organization_id)
    for c in kinds["compromiso"]:
        c["department"] = depts.get(c.pop("responsible_user_id") or "", None)
    for p in proposals:
        p.pop("responsible_user_id", None)

    sections = svc.sections_of(m)
    policy = svc.policy_for(db, m.organization_id)
    return {
        "template": template, "template_title": title, "include": list(include),
        "title": svc.title_of(m), "organization": org.name if org else "", "classification": m.classification,
        "generated_by": user.full_name if user else "", "generated_at": _fmt_dt(utcnow()),
        "meta": {"date": (svc.reference_date(m)).date().isoformat(), "start": _fmt_dt(m.started_at),
                 "end": _fmt_dt(m.ended_at), "duration": _duration(m.duration_seconds),
                 "modality": MODALITY[m.modality], "platform": PLATFORM.get(m.platform or "", None),
                 "series": m.series},
        "participants": [{"name": svc.dec(m, "participant", p.name_enc), "internal": bool(p.user_id),
                          "from_transcript": p.source == "transcripcion"} for p in svc.participants(db, m)],
        "sections": {k: {"text": v["text"], "note": SOURCE_NOTE.get(v.get("source", "manual"))}
                     for k, v in sections.items()},
        "topics": kinds["tema"], "decisions": kinds["decision"], "commitments": kinds["compromiso"],
        "risks": kinds["riesgo"], "questions": kinds["pregunta"],
        "pending": [d for d in kinds["decision"] if d.get("state_key") != "acordada"],
        "proposals": proposals,
        "style": dict(policy.template),
    }


def generate(db: Session, ctx: ActorCtx, meeting_id: str, template: str) -> MeetingReport:
    if template not in TEMPLATES:
        raise AppError(400, "invalid_template", "Formato de informe no válido.")
    m, _ = svc.get_meeting(db, ctx, meeting_id, "editor")
    content = snapshot(db, ctx, m, template)
    r = MeetingReport(organization_id=ctx.org_id, meeting_id=m.id, template=template, created_by=ctx.user_id,
                      content_enc="")
    db.add(r)
    db.flush()
    r.content_enc = encrypt_field(json.dumps(content, ensure_ascii=False, default=str), _aad(r))
    db.commit()
    audit.record("meetings.report_generate", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"report": r.id, "template": template})
    return r


def reports_of(db: Session, m: Meeting) -> list[MeetingReport]:
    return list(db.scalars(select(MeetingReport).where(MeetingReport.meeting_id == m.id)
                           .order_by(MeetingReport.created_at.desc())))


def content_of(r: MeetingReport) -> dict[str, Any]:
    return json.loads(decrypt_field(r.content_enc, _aad(r)))


def get_report(db: Session, ctx: ActorCtx, meeting_id: str, report_id: str) -> tuple[Meeting, MeetingReport]:
    m, _ = svc.get_meeting(db, ctx, meeting_id, "viewer")
    r = db.scalar(select(MeetingReport).where(MeetingReport.id == report_id, MeetingReport.meeting_id == m.id))
    if r is None:
        raise AppError(404, "not_found", "Informe no encontrado.")
    return m, r


def delete_report(db: Session, ctx: ActorCtx, meeting_id: str, report_id: str) -> None:
    m, _ = svc.get_meeting(db, ctx, meeting_id, "editor")
    _, r = get_report(db, ctx, meeting_id, report_id)
    db.delete(r)
    db.commit()
    audit.record("meetings.report_delete", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"report": report_id})


# ---------------------------------------------------------------- common text model

def blocks(c: dict[str, Any]) -> list[tuple[str, Any]]:
    """Report as a list of (kind, payload): ("h", title), ("p", text), ("note", text), ("kv", pairs),
    ("list", [str]), ("table", (headers, rows)). Renderers turn this into PDF or DOCX."""
    out: list[tuple[str, Any]] = []
    meta = c["meta"]
    for part in c["include"]:
        if part == "meta":
            pairs = [("Fecha", meta["date"]), ("Inicio", meta["start"]), ("Fin", meta["end"]),
                     ("Duración", meta["duration"]),
                     ("Modalidad", meta["modality"] + (f" · {meta['platform']}" if meta["platform"] else "")),
                     ("Serie", meta["series"])]
            out.append(("kv", [(k, v) for k, v in pairs if v]))
        elif part == "participants":
            out.append(("h", "Participantes identificados"))
            if c["participants"]:
                out.append(("list", [p["name"] + (" (nombre tomado de la transcripción)" if p["from_transcript"] else "")
                                     for p in c["participants"]]))
            else:
                out.append(("note", "No se registraron participantes."))
        elif part in SECTION_TITLES:
            out.append(("h", SECTION_TITLES[part]))
            sec = c["sections"].get(part)
            if sec:
                out.append(("p", sec["text"]))
                if sec["note"]:
                    out.append(("note", sec["note"]))
            else:
                out.append(("note", "Sin información registrada."))
        elif part == "topics":
            out += _items("Temas tratados", c["topics"])
        elif part == "decisions":
            out.append(("h", "Decisiones"))
            out += _rows(c["decisions"], lambda d: f"{d['text']} — {d['state']}")
        elif part == "commitments":
            out += _commitments("Compromisos", c["commitments"])
        elif part == "risks":
            out += _items("Riesgos", c["risks"])
        elif part == "pending":
            out.append(("h", "Problemas y decisiones pendientes"))
            out += _rows(c["pending"], lambda d: f"{d['text']} — {d['state']}")
        elif part == "questions":
            out += _items("Preguntas sin resolver", c["questions"])
        elif part == "references":
            refs = [(r, x["text"]) for k in ("topics", "decisions", "commitments", "risks", "questions")
                    for x in c[k] for r in x["refs"][:3]]
            out.append(("h", "Referencias temporales de la transcripción"))
            out += [("list", [f"{r} — {t}" for r, t in refs])] if refs else [("note", "Sin referencias.")]
        elif part == "proposals" and c["proposals"]:
            out.append(("h", "Propuestas de IA sin confirmar"))
            out.append(("note", "Detectadas por la IA y todavía no revisadas por una persona: no son hechos "
                                "confirmados de la reunión."))
            out += _rows(c["proposals"], lambda p: f"[{p['kind']}] {p['text']}")
        elif part == "by_department":
            groups: dict[str, list[dict[str, Any]]] = {}
            for x in c["commitments"]:
                groups.setdefault(x.get("department") or "Sin departamento asignado", []).append(x)
            if not groups:
                out += [("h", "Compromisos por departamento"), ("note", "No hay compromisos confirmados.")]
            for dept, entries in sorted(groups.items()):
                out += _commitments(dept, entries)
    return out


def _rows(entries: list[dict[str, Any]], label) -> list[tuple[str, Any]]:
    if not entries:
        return [("note", "Ninguno registrado.")]
    out: list[tuple[str, Any]] = []
    for e in entries:
        refs = f" · Minuto {', '.join(e['refs'][:3])}" if e["refs"] else ""
        out.append(("item", (label(e), f"{e['origin']}{refs}", e.get("detail"))))
    return out


def _items(title: str, entries: list[dict[str, Any]]) -> list[tuple[str, Any]]:
    return [("h", title), *_rows(entries, lambda e: e["text"])]


def _commitments(title: str, entries: list[dict[str, Any]]) -> list[tuple[str, Any]]:
    if not entries:
        return [("h", title), ("note", "No hay compromisos confirmados.")]
    rows = [[e["text"], e["responsible"] or "Sin responsable (por confirmar)", e["due"] or "Sin fecha",
             e["status"], ", ".join(e["refs"][:3]) or "—"] for e in entries]
    return [("h", title), ("table", (["Compromiso", "Responsable", "Fecha", "Estado", "Minuto"], rows))]


# ---------------------------------------------------------------- renderers

def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


class _MeetingPdf(_Pdf):
    def __init__(self, c: dict[str, Any]):
        super().__init__(ReportMeta(title=c["title"], organization=c["organization"], generated_by=c["generated_by"],
                                    classification=c["classification"], source=c["template_title"], details=[]))
        self.style = c["style"]
        self.accent = _rgb(c["style"].get("accent") or "#d9480f")

    def header(self):
        self.set_font(self.family, "B", 8)
        self.set_text_color(*INK_2)
        label = CLASSIFICATION_LABEL.get(self.meta.classification, self.meta.classification).upper()
        head = self.style.get("header") or self.meta.organization
        self.cell(0, 5, self.t(f"{head}  ·  CLASIFICACIÓN: {label}"), align="L")
        self.ln(8)

    def footer(self):
        self.set_y(-12)
        self.set_font(self.family, "", 7)
        self.set_text_color(*INK_2)
        foot = self.style.get("footer") or "CORPUS AI"
        self.cell(0, 5, self.t(f"{foot} · Generado por {self.meta.generated_by}"), align="L")
        self.cell(0, 5, self.t(f"Página {self.page_no()}/{{nb}}"), align="R")


def to_pdf(c: dict[str, Any]) -> bytes:
    pdf = _MeetingPdf(c)
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.set_font(pdf.family, "B", 9)
    pdf.set_text_color(*pdf.accent)
    pdf.multi_cell(0, 5, pdf.t(c["template_title"].upper()))
    pdf.set_font(pdf.family, "B", 16)
    pdf.set_text_color(*INK)
    pdf.multi_cell(0, 8, pdf.t(c["title"]))
    pdf.ln(2)
    for kind, payload in blocks(c):
        if kind == "h":
            if pdf.get_y() > 255:
                pdf.add_page()
            pdf.ln(3)
            pdf.set_font(pdf.family, "B", 11)
            pdf.set_text_color(*pdf.accent)
            pdf.multi_cell(0, 6, pdf.t(payload))
        elif kind == "p":
            pdf.set_font(pdf.family, "", 9.5)
            pdf.set_text_color(*INK)
            pdf.multi_cell(0, 5, pdf.t(payload))
        elif kind == "note":
            pdf.set_font(pdf.family, "", 8)
            pdf.set_text_color(*INK_2)
            pdf.multi_cell(0, 4.5, pdf.t(payload))
        elif kind == "kv":
            pdf.set_font(pdf.family, "", 8.5)
            for k, v in payload:
                pdf.set_text_color(*INK_2)
                pdf.cell(28, 5, pdf.t(k))
                pdf.set_text_color(*INK)
                pdf.multi_cell(0, 5, pdf.t(v))
        elif kind == "list":
            pdf.set_font(pdf.family, "", 9)
            pdf.set_text_color(*INK)
            for line in payload:
                pdf.multi_cell(0, 5, pdf.t(f"• {line}"))
        elif kind == "item":
            text, origin, detail = payload
            pdf.set_font(pdf.family, "", 9.5)
            pdf.set_text_color(*INK)
            pdf.multi_cell(0, 5, pdf.t(f"• {text}"))
            pdf.set_font(pdf.family, "", 7.5)
            pdf.set_text_color(*INK_2)
            pdf.multi_cell(0, 4, pdf.t(f"   {origin}" + (f" · {detail}" if detail else "")))
        elif kind == "table":
            headers, rows = payload
            pdf.set_font(pdf.family, "", 8)
            pdf.set_text_color(*INK)
            with pdf.table(col_widths=(70, 38, 22, 22, 28), line_height=4.6, borders_layout="HORIZONTAL_LINES",
                           cell_fill_mode="NONE") as table:
                table.row([pdf.t(h) for h in headers])
                for r in rows:
                    table.row([pdf.t(v) for v in r])
    pdf.ln(4)
    pdf.set_font(pdf.family, "", 7)
    pdf.set_text_color(*INK_2)
    pdf.multi_cell(0, 4, pdf.t(f"Generado el {c['generated_at']}. Cada elemento indica si lo registró una persona o "
                               "si es una propuesta de IA; las interpretaciones de IA se señalan como tales."))
    return bytes(pdf.output())


def to_docx(c: dict[str, Any]) -> bytes:
    doc = DocxDocument()
    accent = RGBColor(*_rgb(c["style"].get("accent") or "#d9480f"))
    style = doc.styles["Normal"]
    style.font.name = "Arial"
    style.font.size = Pt(10)
    section = doc.sections[0]
    label = CLASSIFICATION_LABEL.get(c["classification"], c["classification"]).upper()
    section.header.paragraphs[0].text = f"{c['style'].get('header') or c['organization']} · CLASIFICACIÓN: {label}"
    section.footer.paragraphs[0].text = f"{c['style'].get('footer') or 'CORPUS AI'} · Generado por {c['generated_by']}"
    kicker = doc.add_paragraph()
    run = kicker.add_run(c["template_title"].upper())
    run.bold, run.font.color.rgb, run.font.size = True, accent, Pt(9)
    title = doc.add_paragraph()
    run = title.add_run(c["title"])
    run.bold, run.font.size = True, Pt(18)
    for kind, payload in blocks(c):
        if kind == "h":
            p = doc.add_paragraph()
            r = p.add_run(payload)
            r.bold, r.font.size, r.font.color.rgb = True, Pt(12), accent
        elif kind == "p":
            for para in str(payload).split("\n"):
                doc.add_paragraph(para)
        elif kind == "note":
            r = doc.add_paragraph().add_run(payload)
            r.italic, r.font.size = True, Pt(8.5)
        elif kind == "kv":
            for k, v in payload:
                p = doc.add_paragraph()
                p.add_run(f"{k}: ").bold = True
                p.add_run(str(v))
        elif kind == "list":
            for line in payload:
                doc.add_paragraph(str(line), style="List Bullet")
        elif kind == "item":
            text, origin, detail = payload
            doc.add_paragraph(text, style="List Bullet")
            r = doc.add_paragraph().add_run(origin + (f" · {detail}" if detail else ""))
            r.font.size = Pt(8)
        elif kind == "table":
            headers, rows = payload
            t = doc.add_table(rows=1, cols=len(headers))
            t.style = "Table Grid"
            for i, h in enumerate(headers):
                t.rows[0].cells[i].text = h
            for r in rows:
                cells = t.add_row().cells
                for i, v in enumerate(r):
                    cells[i].text = str(v)
    end = doc.add_paragraph()
    end.alignment = WD_ALIGN_PARAGRAPH.LEFT
    r = end.add_run(f"Generado el {c['generated_at']} con CORPUS AI.")
    r.font.size = Pt(8)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def to_xlsx(c: dict[str, Any]) -> bytes:
    wb = Workbook()
    bold = Font(bold=True)
    ws = wb.active
    ws.title = "Compromisos"
    ws.append(["Compromiso", "Responsable", "Departamento", "Fecha", "Estado", "Origen", "Minuto"])
    for x in c["commitments"]:
        ws.append([safe_cell(v) for v in (x["text"], x["responsible"] or "Sin responsable", x.get("department") or "",
                                          x["due"] or "Sin fecha", x["status"], x["origin"], ", ".join(x["refs"]))])
    dec_ws = wb.create_sheet("Decisiones")
    dec_ws.append(["Decisión", "Estado", "Origen", "Minuto"])
    for x in c["decisions"]:
        dec_ws.append([safe_cell(v) for v in (x["text"], x["state"], x["origin"], ", ".join(x["refs"]))])
    risk_ws = wb.create_sheet("Riesgos")
    risk_ws.append(["Riesgo", "Origen", "Minuto"])
    for x in c["risks"]:
        risk_ws.append([safe_cell(v) for v in (x["text"], x["origin"], ", ".join(x["refs"]))])
    info = wb.create_sheet("Información")
    for k, v in (("Reunión", c["title"]), ("Informe", c["template_title"]), ("Organización", c["organization"]),
                 ("Clasificación", CLASSIFICATION_LABEL.get(c["classification"])), ("Fecha", c["meta"]["date"]),
                 ("Generado por", c["generated_by"]), ("Generado el", c["generated_at"]),
                 ("Nota", "Solo elementos registrados por una persona o propuestas de IA confirmadas.")):
        info.append([k, safe_cell(v)])
    for sheet in wb.worksheets:
        for cell in sheet[1]:
            cell.font = bold
        sheet.column_dimensions["A"].width = 60
        for col in "BCDEFG":
            sheet.column_dimensions[col].width = 22
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


RENDERERS = {"pdf": (to_pdf, "application/pdf"),
             "docx": (to_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
             "xlsx": (to_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}


def export(db: Session, ctx: ActorCtx, meeting_id: str, report_id: str, fmt: str) -> tuple[bytes, str, str]:
    if fmt not in RENDERERS:
        raise AppError(400, "invalid_format", "Formato de exportación no válido.")
    m, r = get_report(db, ctx, meeting_id, report_id)
    c = content_of(r)
    render, media = RENDERERS[fmt]
    data = render(c)
    audit.record("meetings.report_export", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"report": r.id, "format": fmt, "template": r.template})
    safe = "".join(ch if ch.isalnum() else "-" for ch in c["template_title"].lower())
    return data, media, f"{safe}-{c['meta']['date']}.{fmt}"
