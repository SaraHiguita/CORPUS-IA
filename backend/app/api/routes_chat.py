"""Assistant conversations (private to their author) and the AI authorization settings."""

from __future__ import annotations

from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, require
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import limiter
from app.core.security import utcnow
from app.db.session import get_db
from app.models import AiUsage, Document, User
from app.schemas.chat import (AiSettingsIn, AiSettingsOut, ChatStatusOut, ConversationDetailOut, ConversationOut,
                              MessageIn, RenameIn, UsageRowOut)
from app.schemas.common import Message
from app.services import chat, chat_export, documents

router = APIRouter(prefix="/api/chat", tags=["chat"])
admin = APIRouter(prefix="/api/admin/ai", tags=["admin"])


def _provider_label() -> str:
    base = get_settings().anthropic_base_url or ""
    return "OpenRouter" if "openrouter" in base.lower() else "Anthropic (Claude)"


def _conv_out(c) -> ConversationOut:
    return ConversationOut(id=c.id, title=chat.title_of(c), created_at=c.created_at, updated_at=c.updated_at)


@router.get("/status", response_model=ChatStatusOut)
def status(ctx: AuthContext = Depends(require("ai:use")), db: Session = Depends(get_db)):
    policy = chat.ai_settings(db, ctx.org.id)
    db.commit()
    visible = documents.access_filter(ctx.actor_ctx(), ctx.membership.department_id)
    count = db.scalar(select(func.count()).select_from(Document).where(visible, Document.status == "ready")) or 0
    return ChatStatusOut(enabled=policy.enabled, allow_documents=policy.allow_documents, provider=_provider_label(),
                         model=get_settings().ai_model, searchable_documents=count)


@router.get("/conversations", response_model=list[ConversationOut])
def conversations(ctx: AuthContext = Depends(require("ai:use")), db: Session = Depends(get_db)):
    return [_conv_out(c) for c in chat.list_conversations(db, ctx.actor_ctx())]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailOut)
def conversation(conversation_id: str, ctx: AuthContext = Depends(require("ai:use")), db: Session = Depends(get_db)):
    c = chat.get_conversation(db, ctx.actor_ctx(), conversation_id)
    return ConversationDetailOut(**_conv_out(c).model_dump(), messages=chat.display_messages(c))


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
def rename(conversation_id: str, body: RenameIn, ctx: AuthContext = Depends(require("ai:use")),
           db: Session = Depends(get_db)):
    return _conv_out(chat.rename_conversation(db, ctx.actor_ctx(), conversation_id, body.title))


@router.delete("/conversations/{conversation_id}", response_model=Message)
def delete(conversation_id: str, ctx: AuthContext = Depends(require("ai:use")), db: Session = Depends(get_db)):
    chat.delete_conversation(db, ctx.actor_ctx(), conversation_id)
    return Message()


@router.post("/messages")
def send(body: MessageIn, ctx: AuthContext = Depends(require("ai:use")), db: Session = Depends(get_db)):
    if any(len(a) > 36 for a in body.attachments):
        raise AppError(400, "invalid_attachment", "Adjunto no válido.")
    turn = chat.prepare_turn(db, ctx.actor_ctx(), ctx.membership.department_id, ctx.org.name,
                             body.conversation_id, body.content, body.use_documents,
                             attachment_ids=body.attachments, knowledge_base_id=body.knowledge_base_id)
    return StreamingResponse(chat.run_turn(turn), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/conversations/{conversation_id}/export")
def export(conversation_id: str, format: str = Query("md", pattern="^(md|pdf|docx)$"),  # noqa: A002
           ctx: AuthContext = Depends(require("ai:use")), db: Session = Depends(get_db)):
    if not limiter.hit(f"chat-export:{ctx.user.id}", 30, 3600):
        raise AppError(429, "rate_limited", "Demasiadas exportaciones. Inténtelo más tarde.")
    data, media, title = chat_export.export(db, ctx.actor_ctx(), conversation_id, format, ctx.org.name,
                                            ctx.user.full_name)
    name = f"{title[:80]}.{format}"
    fallback = "".join(ch if ch.isascii() and ch.isalnum() or ch in "._-" else "_" for ch in name)
    return Response(content=data, media_type=media,
                    headers={"Content-Disposition": f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name)}",
                             "Cache-Control": "no-store"})


# ---------------------------------------------------------------- organization settings (owner)

def _settings_out(db: Session, org_id: str) -> AiSettingsOut:
    row = chat.ai_settings(db, org_id)
    db.commit()
    name = db.scalar(select(User.full_name).where(User.id == row.authorized_by)) if row.authorized_by else None
    s = get_settings()
    return AiSettingsOut(enabled=row.enabled, allow_documents=row.allow_documents,
                         max_classification=row.max_classification, monthly_token_limit=row.monthly_token_limit,
                         authorized_by_name=name, authorized_at=row.authorized_at, provider=_provider_label(),
                         model=s.ai_model, month_tokens=chat.month_tokens(db, org_id))


@admin.get("", response_model=AiSettingsOut)
def get_ai_settings(ctx: AuthContext = Depends(require("ai:configure")), db: Session = Depends(get_db)):
    return _settings_out(db, ctx.org.id)


@admin.patch("", response_model=AiSettingsOut)
def patch_ai_settings(body: AiSettingsIn, ctx: AuthContext = Depends(require("ai:configure")),
                      db: Session = Depends(get_db)):
    chat.update_settings(db, ctx.actor_ctx(), enabled=body.enabled, allow_documents=body.allow_documents,
                         max_classification=body.max_classification, monthly_token_limit=body.monthly_token_limit,
                         set_limit="monthly_token_limit" in body.model_fields_set)
    return _settings_out(db, ctx.org.id)


@admin.get("/usage", response_model=list[UsageRowOut])
def usage(ctx: AuthContext = Depends(require("ai:configure")), db: Session = Depends(get_db)):
    now = utcnow()
    start: datetime = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = db.execute(
        select(AiUsage.user_id, User.full_name, func.count(), func.sum(AiUsage.input_tokens),
               func.sum(AiUsage.output_tokens), func.sum(AiUsage.cache_read_tokens))
        .join(User, User.id == AiUsage.user_id)
        .where(AiUsage.organization_id == ctx.org.id, AiUsage.created_at >= start)
        .group_by(AiUsage.user_id, User.full_name)
        .order_by(func.sum(AiUsage.output_tokens).desc()))
    return [UsageRowOut(user_id=u, full_name=n, requests=c, input_tokens=int(i or 0), output_tokens=int(o or 0),
                        cache_read_tokens=int(r or 0)) for u, n, c, i, o, r in rows]
