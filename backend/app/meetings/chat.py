"""Contextual chat about one meeting ("¿Qué se decidió?", "¿Quién se comprometió a...?").

Same pipeline and protections as the assistant (services/chat.py): organization authorization,
budget, rate limit, DLP masking, encrypted storage, audit and streaming. Grounding comes only from
this meeting (transcript fragments with their minute, registered items, narrative sections), the
previous meeting of the same series (for comparisons) and linked documents the user can read.
Everything is sent as document blocks with citations: data, never instructions.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import encrypt_field
from app.core.errors import AppError
from app.core.ratelimit import limiter
from app.core.redaction import redact
from app.core.security import utcnow
from app.meetings.analysis import ai_gate, mmss
from app.models import ChatMessage, Conversation, Meeting
from app.models.base import new_id
from app.services import chat, retrieval
from app.services import meetings as svc
from app.services.organizations import ActorCtx

MAX_SEGMENTS = 10
SYSTEM_PROMPT = chat.SYSTEM_PROMPT + """

En esta conversación respondes sobre una reunión concreta. Los bloques de documento son fragmentos de su transcripción (con el minuto y quién habla), los elementos registrados (decisiones, compromisos, riesgos, preguntas), los resúmenes y, si existe, la reunión anterior de la misma serie. Cita el fragmento que respalda cada afirmación. Distingue lo confirmado por una persona de las propuestas de IA sin confirmar y de las interpretaciones. Si la respuesta no está en el material, dilo."""


def conversation_for(db: Session, ctx: ActorCtx, m: Meeting) -> Conversation | None:
    return db.scalar(select(Conversation).where(Conversation.organization_id == ctx.org_id,
                                                Conversation.user_id == ctx.user_id,
                                                Conversation.meeting_id == m.id)
                     .order_by(Conversation.updated_at.desc()).limit(1))


def history(db: Session, ctx: ActorCtx, meeting_id: str) -> list[dict[str, Any]]:
    m, _ = svc.get_meeting(db, ctx, meeting_id)
    conv = conversation_for(db, ctx, m)
    return chat.display_messages(conv) if conv else []


def clear(db: Session, ctx: ActorCtx, meeting_id: str) -> None:
    m, _ = svc.get_meeting(db, ctx, meeting_id)
    conv = conversation_for(db, ctx, m)
    if conv is not None:
        db.delete(conv)
        db.commit()


def _items_text(db: Session, m: Meeting) -> str:
    lines: list[str] = []
    sections = svc.sections_of(m)
    names = {"objective": "Objetivo", "summary": "Resumen", "conclusions": "Conclusiones", "next_steps": "Próximos pasos"}
    for key, label in names.items():
        if key in sections:
            src = " (interpretación de IA sin revisar)" if sections[key].get("source") == "ia" else ""
            lines.append(f"{label}{src}: {sections[key]['text']}")
    kinds = {"tema": "Tema", "decision": "Decisión", "compromiso": "Compromiso", "riesgo": "Riesgo",
             "pregunta": "Pregunta abierta"}
    for it in svc.items(db, m):
        if it.review == "descartado":
            continue
        state = "confirmado" if it.review == "confirmado" else "propuesta de IA sin confirmar"
        extra = ""
        if it.kind == "decision":
            extra = f"; estado: {it.decision_state}"
        if it.kind == "compromiso":
            who = svc.dec(m, "responsible", it.responsible_enc) or "sin responsable"
            extra = f"; responsable: {who}; fecha: {it.due_date or 'sin fecha'}; estado: {it.status}"
        lines.append(f"- {kinds[it.kind]} ({state}{extra}): {svc.dec(m, 'item', it.text_enc)}")
    return "\n".join(lines)


def _relevant_segments(m: Meeting, segs, question: str) -> list[list]:
    wanted = svc.tokens(question)
    scored = sorted(((len(wanted & svc.tokens(svc.segment_text(m, s))), i) for i, s in enumerate(segs)), reverse=True)
    chosen: set[int] = set()
    for score, i in scored[:MAX_SEGMENTS]:
        if score == 0 and chosen:
            break
        chosen.update({i - 1, i, i + 1} if score else {i})
    if not chosen:   # nothing matched: give the opening of the meeting
        chosen = set(range(min(len(segs), MAX_SEGMENTS)))
    runs: list[list] = []
    for i in sorted(x for x in chosen if 0 <= x < len(segs)):
        if runs and runs[-1][-1][0] == i - 1:
            runs[-1].append((i, segs[i]))
        else:
            runs.append([(i, segs[i])])
    return [[s for _, s in r] for r in runs]


def prepare(db: Session, ctx: ActorCtx, department_id: str | None, org_name: str, meeting_id: str,
            content: str) -> chat.Turn:
    s = get_settings()
    m, _ = svc.get_meeting(db, ctx, meeting_id)
    ai_gate(db, ctx, m)
    if not limiter.hit(f"ai:{ctx.user_id}", s.ai_user_requests, s.ai_user_window_seconds):
        raise AppError(429, "rate_limited", "Ha enviado demasiados mensajes. Espere unos minutos.")
    text = content.strip()
    if not text:
        raise AppError(400, "empty_message", "Escriba un mensaje.")
    policy = chat.ai_settings(db, ctx.org_id)

    conv = conversation_for(db, ctx, m)
    created = conv is None
    if conv is None:
        conv = Conversation(id=new_id(), organization_id=ctx.org_id, user_id=ctx.user_id, title_enc="",
                            meeting_id=m.id)
        conv.title_enc = encrypt_field(f"Reunión: {svc.title_of(m)}"[:120], chat._title_aad(conv))
        db.add(conv)
        db.flush()
    elif len(conv.messages) >= chat.MAX_MESSAGES_PER_CONVERSATION:
        raise AppError(409, "conversation_full", "La conversación es muy larga. Bórrela para empezar otra.")
    api_aad = chat._msg_aad(conv.id, ctx.org_id, "api")
    hist = [{"role": msg.role, "content": json.loads(chat.decrypt_field(msg.api_content_enc, api_aad))}
            for msg in conv.messages if msg.api_content_enc]

    blocks: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    redactions = 0

    def add(title: str, body: str, source: dict[str, Any]) -> None:
        nonlocal redactions
        body, n = redact(body)
        redactions += n
        if not body.strip():
            return
        blocks.append({"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": body},
                       "title": title, "citations": {"enabled": True}})
        sources.append({"n": len(sources) + 1, "title": title, **source})

    add("Elementos registrados y resúmenes", _items_text(db, m) or "No hay elementos registrados.",
        {"kind": "summary"})
    for run in _relevant_segments(m, svc.segments(db, m), text):
        body = "\n".join(f"[{mmss(x.start_ms)}] {svc.segment_speaker(m, x)}: {svc.segment_text(m, x)}" for x in run)
        add(f"Transcripción {mmss(run[0].start_ms)}–{mmss(run[-1].end_ms)}", body,
            {"kind": "segment", "segment_id": run[0].id, "start_ms": run[0].start_ms})
    prev = svc.previous_in_series(db, ctx, m)
    if prev is not None and prev.classification in retrieval.allowed_classifications(policy.max_classification) \
            and "analisis_ia" in svc.consented_scopes(db, prev):
        add(f"Reunión anterior de la serie: {svc.title_of(prev)} ({svc.reference_date(prev).date()})",
            _items_text(db, prev) or "Sin elementos registrados.", {"kind": "previous", "meeting_id": prev.id})
    if policy.allow_documents:
        linked = {d.id for d in svc.linked_documents(db, ctx, department_id, m)}
        if linked:
            hits = [h for h in retrieval.search(db, ctx, department_id, text, limit=20,
                                                max_classification=policy.max_classification)
                    if h.document_id in linked][:3]
            for h in hits:
                add(f"{h.title}" + (f" — página {h.page}" if h.page else ""), h.text,
                    {"kind": "document", "document_id": h.document_id, "page": h.page})

    clean_text, n = redact(text)
    redactions += n
    blocks.append({"type": "text", "text": clean_text})
    user_msg = ChatMessage(organization_id=ctx.org_id, conversation_id=conv.id, role="user", redactions=redactions,
                           display_enc=encrypt_field(json.dumps({"text": text, "sources": sources, "citations": []}),
                                                     chat._msg_aad(conv.id, ctx.org_id, "display")),
                           api_content_enc=encrypt_field(json.dumps(blocks), api_aad))
    db.add(user_msg)
    conv.updated_at = utcnow()
    db.commit()
    return chat.Turn(ctx=ctx, conversation_id=conv.id, created=created, title=chat.title_of(conv),
                     system=SYSTEM_PROMPT.format(org=org_name), messages=[*hist, {"role": "user", "content": blocks}],
                     sources=sources, redactions=redactions, user_message_id=user_msg.id)
