"""Knowledge bases and document comparison (phase 9).

Knowledge bases are named collections that scope search and the assistant. They never grant
access: every query still applies ``documents.access_filter``, so a person sees (and the model
receives) only the documents of a base that they could already read. Creating and filling bases
is for ``documents:manage``.

Comparison is a plain text diff of the extracted text (difflib), computed on the server for two
documents the person can read. It does not use AI and does not interpret the differences.
"""

from __future__ import annotations

import difflib
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, not_found
from app.models import Document, DocumentChunk, KnowledgeBase, KnowledgeBaseDocument
from app.services import audit, documents
from app.services.organizations import ActorCtx

MAX_COMPARE_LINES = 6000
MAX_DIFF_LINES = 1500


# ---------------------------------------------------------------- knowledge bases

def get_base(db: Session, ctx: ActorCtx, kb_id: str) -> KnowledgeBase:
    kb = db.scalar(select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.organization_id == ctx.org_id))
    if kb is None:
        raise not_found("Base de conocimiento")
    return kb


def base_document_ids(kb_id: str):
    """Subquery of document ids in a base (callers always add the org and access filters)."""
    return select(KnowledgeBaseDocument.document_id).where(KnowledgeBaseDocument.knowledge_base_id == kb_id)


def list_bases(db: Session, ctx: ActorCtx, department_id: str | None) -> list[tuple[KnowledgeBase, int]]:
    """Every base of the organization with the number of its documents *this person* can see."""
    visible = (select(KnowledgeBaseDocument.knowledge_base_id, func.count().label("n"))
               .join(Document, Document.id == KnowledgeBaseDocument.document_id)
               .where(KnowledgeBaseDocument.organization_id == ctx.org_id, documents.access_filter(ctx, department_id))
               .group_by(KnowledgeBaseDocument.knowledge_base_id).subquery())
    rows = db.execute(select(KnowledgeBase, func.coalesce(visible.c.n, 0))
                      .outerjoin(visible, visible.c.knowledge_base_id == KnowledgeBase.id)
                      .where(KnowledgeBase.organization_id == ctx.org_id)
                      .order_by(KnowledgeBase.name))
    return [(kb, int(n)) for kb, n in rows]


def _clean_name(name: str) -> str:
    name = " ".join(name.split())[:120]
    if not name:
        raise AppError(400, "invalid_name", "Escriba un nombre.")
    return name


def create_base(db: Session, ctx: ActorCtx, name: str, description: str) -> KnowledgeBase:
    kb = KnowledgeBase(organization_id=ctx.org_id, name=_clean_name(name), description=description.strip()[:500],
                       created_by=ctx.user_id)
    db.add(kb)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "duplicate_name", "Ya existe una base de conocimiento con ese nombre.") from None
    audit.record("knowledge.create", "success", ctx.actor(), resource_type="knowledge_base", resource_id=kb.id)
    return kb


def update_base(db: Session, ctx: ActorCtx, kb_id: str, name: str | None, description: str | None) -> KnowledgeBase:
    kb = get_base(db, ctx, kb_id)
    if name is not None:
        kb.name = _clean_name(name)
    if description is not None:
        kb.description = description.strip()[:500]
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "duplicate_name", "Ya existe una base de conocimiento con ese nombre.") from None
    audit.record("knowledge.update", "success", ctx.actor(), resource_type="knowledge_base", resource_id=kb.id)
    return kb


def delete_base(db: Session, ctx: ActorCtx, kb_id: str) -> None:
    kb = get_base(db, ctx, kb_id)
    db.delete(kb)  # the documents themselves are untouched
    db.commit()
    audit.record("knowledge.delete", "success", ctx.actor(), resource_type="knowledge_base", resource_id=kb_id)


def base_documents(db: Session, ctx: ActorCtx, department_id: str | None, kb_id: str) -> list[Document]:
    get_base(db, ctx, kb_id)
    return list(db.scalars(documents.visible_documents(ctx, department_id)
                           .where(Document.id.in_(base_document_ids(kb_id)))
                           .order_by(Document.title)))


def add_document(db: Session, ctx: ActorCtx, department_id: str | None, kb_id: str, doc_id: str) -> None:
    kb = get_base(db, ctx, kb_id)
    doc = documents.get_document(db, ctx, department_id, doc_id)  # 404 if not visible / other organization
    exists = db.scalar(select(func.count()).select_from(KnowledgeBaseDocument)
                       .where(KnowledgeBaseDocument.knowledge_base_id == kb.id,
                              KnowledgeBaseDocument.document_id == doc.id))
    if exists:
        return
    db.add(KnowledgeBaseDocument(organization_id=ctx.org_id, knowledge_base_id=kb.id, document_id=doc.id,
                                 added_by=ctx.user_id))
    db.commit()
    audit.record("knowledge.add_document", "success", ctx.actor(), resource_type="knowledge_base",
                 resource_id=kb.id, details={"document": doc.id})


def remove_document(db: Session, ctx: ActorCtx, kb_id: str, doc_id: str) -> None:
    kb = get_base(db, ctx, kb_id)
    db.execute(delete(KnowledgeBaseDocument).where(KnowledgeBaseDocument.knowledge_base_id == kb.id,
                                                   KnowledgeBaseDocument.document_id == doc_id,
                                                   KnowledgeBaseDocument.organization_id == ctx.org_id))
    db.commit()
    audit.record("knowledge.remove_document", "success", ctx.actor(), resource_type="knowledge_base",
                 resource_id=kb.id, details={"document": doc_id})


def bases_of_documents(db: Session, ctx: ActorCtx, doc_ids: list[str]) -> dict[str, list[str]]:
    if not doc_ids:
        return {}
    out: dict[str, list[str]] = {}
    rows = db.execute(select(KnowledgeBaseDocument.document_id, KnowledgeBase.id)
                      .join(KnowledgeBase, KnowledgeBase.id == KnowledgeBaseDocument.knowledge_base_id)
                      .where(KnowledgeBaseDocument.organization_id == ctx.org_id,
                             KnowledgeBaseDocument.document_id.in_(doc_ids)))
    for doc_id, kb_id in rows:
        out.setdefault(doc_id, []).append(kb_id)
    return out


# ---------------------------------------------------------------- comparison

def _lines(db: Session, doc: Document) -> list[str]:
    texts = db.scalars(select(DocumentChunk.text).where(DocumentChunk.document_id == doc.id,
                                                        DocumentChunk.organization_id == doc.organization_id)
                       .order_by(DocumentChunk.ordinal))
    lines = [" ".join(line.split()) for t in texts for line in t.split("\n")]
    return [line for line in lines if line][:MAX_COMPARE_LINES]


def compare(db: Session, ctx: ActorCtx, department_id: str | None, a_id: str, b_id: str) -> dict[str, Any]:
    if a_id == b_id:
        raise AppError(400, "same_document", "Elija dos documentos distintos.")
    a = documents.get_document(db, ctx, department_id, a_id)
    b = documents.get_document(db, ctx, department_id, b_id)
    for d in (a, b):
        if d.status != "ready":
            raise AppError(409, "no_text", f"«{d.title}» no tiene texto extraído para comparar.")
    la, lb = _lines(db, a), _lines(db, b)
    sm = difflib.SequenceMatcher(None, la, lb, autojunk=False)
    blocks: list[dict[str, Any]] = []
    shown = 0
    added = removed = 0
    truncated = False
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            blocks.append({"op": "equal", "count": i2 - i1, "first": la[i1][:300], "last": la[i2 - 1][:300]})
            continue
        removed += i2 - i1
        added += j2 - j1
        if shown >= MAX_DIFF_LINES:
            truncated = True
            continue
        old, new = la[i1:i2], lb[j1:j2]
        shown += len(old) + len(new)
        blocks.append({"op": tag, "a_line": i1 + 1, "b_line": j1 + 1,
                       "removed": [x[:1000] for x in old], "added": [x[:1000] for x in new]})
    audit.record("documents.compare", "success", ctx.actor(), resource_type="document", resource_id=a.id,
                 details={"other": b.id})
    return {"a": {"id": a.id, "title": a.title, "lines": len(la)},
            "b": {"id": b.id, "title": b.title, "lines": len(lb)},
            "similarity": round(sm.ratio(), 4), "added": added, "removed": removed,
            "truncated": truncated, "blocks": blocks}
