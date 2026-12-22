"""Conversation export (phase 9): Markdown, Word and PDF.

Only the author can export (same rule as reading). The file carries the highest classification
of the documents cited in the conversation (never lower than "interno"), so a copy that leaves
the platform keeps its label. The export is audited without content.
"""

from __future__ import annotations

import io
import re
from datetime import UTC
from typing import Any

from docx import Document as DocxDocument
from docx.shared import Pt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Document
from app.services import audit, chat
from app.services.organizations import ActorCtx
from app.services.reports import CLASSIFICATION_LABEL, INK, INK_2, ReportMeta, _Pdf, highest_classification

FORMATS = {"md": "text/markdown; charset=utf-8", "pdf": "application/pdf",
           "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
ROLE_LABEL = {"user": "Usted", "assistant": "CORPUS AI"}


def _content(db: Session, ctx: ActorCtx, conversation_id: str, org_name: str, author: str) -> dict[str, Any]:
    conv = chat.get_conversation(db, ctx, conversation_id)
    messages = chat.display_messages(conv)
    doc_ids = {s["document_id"] for m in messages for s in m.get("sources") or [] if s.get("document_id")}
    doc_ids |= {a["id"] for m in messages for a in m.get("attachments") or []}
    classes = list(db.scalars(select(Document.classification).where(Document.organization_id == ctx.org_id,
                                                                    Document.id.in_(doc_ids)))) if doc_ids else []
    return {"title": chat.title_of(conv), "organization": org_name, "author": author,
            "classification": highest_classification(["interno", *classes]),
            "created_at": conv.created_at.replace(tzinfo=UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "messages": messages}


def _sources(m: dict[str, Any]) -> list[str]:
    out = []
    for s in m.get("sources") or []:
        if m["role"] == "assistant" and not s.get("cited"):
            continue
        out.append(f"[{s['n']}] {s['title']}" + (f", página {s['page']}" if s.get("page") else ""))
    return out


def _when(m: dict[str, Any]) -> str:
    return m["created_at"].strftime("%Y-%m-%d %H:%M") if m.get("created_at") else ""


def to_markdown(c: dict[str, Any]) -> bytes:
    label = CLASSIFICATION_LABEL[c["classification"]]
    lines = [f"# {c['title']}", "", f"- Organización: {c['organization']}", f"- Clasificación: {label}",
             f"- Exportado por: {c['author']}", f"- Iniciada: {c['created_at']}", ""]
    for m in c["messages"]:
        lines += [f"## {ROLE_LABEL.get(m['role'], m['role'])} · {_when(m)}", ""]
        if m.get("attachments"):
            lines += ["Documentos adjuntos: " + ", ".join(a["title"] for a in m["attachments"]), ""]
        lines += [m.get("text") or "", ""]
        src = _sources(m)
        if src:
            lines += ["Fuentes:", *[f"- {s}" for s in src], ""]
    lines += ["---", "Exportado desde CORPUS AI. Las respuestas del asistente son generadas por IA y deben "
              "verificarse con las fuentes citadas."]
    return "\n".join(lines).encode("utf-8")


_MD_INLINE = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`")


def _plain(text: str) -> str:
    """Markdown to readable plain text for PDF/Word (no markup is interpreted as anything else)."""
    return _MD_INLINE.sub(lambda m: m.group(1) or m.group(2), text)


def to_docx(c: dict[str, Any]) -> bytes:
    doc = DocxDocument()
    doc.styles["Normal"].font.name = "Arial"
    doc.styles["Normal"].font.size = Pt(10)
    label = CLASSIFICATION_LABEL[c["classification"]].upper()
    section = doc.sections[0]
    section.header.paragraphs[0].text = f"{c['organization']} · CLASIFICACIÓN: {label}"
    section.footer.paragraphs[0].text = f"Exportado por {c['author']} · CORPUS AI"
    r = doc.add_paragraph().add_run(c["title"])
    r.bold, r.font.size = True, Pt(16)
    doc.add_paragraph(f"Iniciada: {c['created_at']}")
    for m in c["messages"]:
        p = doc.add_paragraph()
        h = p.add_run(f"{ROLE_LABEL.get(m['role'], m['role'])} · {_when(m)}")
        h.bold = True
        if m.get("attachments"):
            doc.add_paragraph("Documentos adjuntos: " + ", ".join(a["title"] for a in m["attachments"]))
        for para in _plain(m.get("text") or "").split("\n"):
            doc.add_paragraph(para)
        for s in _sources(m):
            q = doc.add_paragraph().add_run(s)
            q.font.size = Pt(8)
    r = doc.add_paragraph().add_run("Las respuestas del asistente son generadas por IA y deben verificarse con las "
                                    "fuentes citadas.")
    r.italic, r.font.size = True, Pt(8)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def to_pdf(c: dict[str, Any]) -> bytes:
    pdf = _Pdf(ReportMeta(title=c["title"], organization=c["organization"], generated_by=c["author"],
                          classification=c["classification"], source="Conversación con el asistente",
                          details=[f"Iniciada: {c['created_at']}"]))
    pdf.alias_nb_pages()
    pdf.add_page()
    pdf.title_block()
    for m in c["messages"]:
        if pdf.get_y() > 260:
            pdf.add_page()
        pdf.ln(2)
        pdf.set_font(pdf.family, "B", 10)
        pdf.set_text_color(*INK)
        pdf.multi_cell(0, 6, pdf.t(f"{ROLE_LABEL.get(m['role'], m['role'])} · {_when(m)}"))
        pdf.set_font(pdf.family, "", 8)
        pdf.set_text_color(*INK_2)
        if m.get("attachments"):
            pdf.multi_cell(0, 4.5, pdf.t("Documentos adjuntos: " + ", ".join(a["title"] for a in m["attachments"])))
        pdf.set_font(pdf.family, "", 9.5)
        pdf.set_text_color(*INK)
        pdf.multi_cell(0, 5, pdf.t(_plain(m.get("text") or "")))
        src = _sources(m)
        if src:
            pdf.set_font(pdf.family, "", 7.5)
            pdf.set_text_color(*INK_2)
            for s in src:
                pdf.multi_cell(0, 4, pdf.t(s))
    pdf.ln(4)
    pdf.set_font(pdf.family, "", 7)
    pdf.set_text_color(*INK_2)
    pdf.multi_cell(0, 4, pdf.t("Las respuestas del asistente son generadas por IA y deben verificarse con las fuentes "
                               "citadas."))
    return bytes(pdf.output())


RENDER = {"md": to_markdown, "docx": to_docx, "pdf": to_pdf}


def export(db: Session, ctx: ActorCtx, conversation_id: str, fmt: str, org_name: str,
           author: str) -> tuple[bytes, str, str]:
    if fmt not in RENDER:
        raise AppError(400, "invalid_format", "Formato de exportación no válido.")
    c = _content(db, ctx, conversation_id, org_name, author)
    data = RENDER[fmt](c)
    audit.record("chat.export", "success", ctx.actor(), resource_type="conversation", resource_id=conversation_id,
                 details={"format": fmt, "classification": c["classification"]})
    return data, FORMATS[fmt], c["title"]
