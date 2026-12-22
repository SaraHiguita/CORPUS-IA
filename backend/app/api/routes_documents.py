"""Documents: upload, list, search, download, reclassify, delete. Organization and access
rules come from the session; nothing in the request can widen them."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, require
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.models import Department, Document, User
from app.repositories import identity as repo
from app.schemas.admin import DepartmentOut
from app.schemas.common import Message
from app.schemas.documents import Classification, DocumentOut, DocumentUpdateIn, SearchHitOut, Visibility
from app.services import audit, documents, retrieval

router = APIRouter(prefix="/api/documents", tags=["documents"])

MEDIA = {"pdf": "application/pdf", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "txt": "text/plain; charset=utf-8", "md": "text/markdown; charset=utf-8", "csv": "text/csv; charset=utf-8"}


def _out(db: Session, ctx: AuthContext, docs: list[Document]) -> list[DocumentOut]:
    user_ids = {d.uploaded_by for d in docs}
    dep_ids = {d.department_id for d in docs if d.department_id}
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_(user_ids))).all()) if user_ids else {}
    deps = dict(db.execute(select(Department.id, Department.name).where(Department.id.in_(dep_ids))).all()) \
        if dep_ids else {}
    manage = "documents:manage" in ctx.permissions
    return [DocumentOut(id=d.id, title=d.title, original_filename=d.original_filename, file_type=d.file_type,
                        size_bytes=d.size_bytes, classification=d.classification, visibility=d.visibility,
                        department_id=d.department_id, department=deps.get(d.department_id), status=d.status,
                        page_count=d.page_count, chunk_count=d.chunk_count, uploaded_by=d.uploaded_by,
                        uploaded_by_name=names.get(d.uploaded_by), created_at=d.created_at,
                        can_edit=manage or d.uploaded_by == ctx.user.id) for d in docs]


@router.get("", response_model=list[DocumentOut])
def list_documents(ctx: AuthContext = Depends(require("ai:use")), db: Session = Depends(get_db)):
    q = documents.visible_documents(ctx.actor_ctx(), ctx.membership.department_id) \
        .order_by(Document.created_at.desc()).limit(500)
    return _out(db, ctx, list(db.scalars(q)))


@router.post("", response_model=DocumentOut, status_code=201)
async def upload(file: UploadFile = File(...), title: str | None = Form(None, max_length=200),
                 classification: Classification = Form("interno"), visibility: Visibility = Form("organization"),
                 department_id: str | None = Form(None, max_length=36),
                 ctx: AuthContext = Depends(require("documents:upload")), db: Session = Depends(get_db)):
    limit = get_settings().max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise AppError(413, "payload_too_large", "El archivo supera el tamaño máximo de 20 MB.")
    doc = documents.upload(db, ctx.actor_ctx(), file.filename or "documento", data, title, classification,
                           visibility, department_id or None)
    return _out(db, ctx, [doc])[0]


@router.get("/search", response_model=list[SearchHitOut])
def search(q: str = Query(min_length=2, max_length=200), ctx: AuthContext = Depends(require("ai:use")),
           db: Session = Depends(get_db)):
    hits = retrieval.search(db, ctx.actor_ctx(), ctx.membership.department_id, q, limit=20, max_classification=None)
    return [SearchHitOut(document_id=h.document_id, title=h.title, page=h.page, excerpt=h.text[:400],
                         classification=h.classification) for h in hits]


@router.get("/departments", response_model=list[DepartmentOut])
def departments(ctx: AuthContext = Depends(require("documents:upload")), db: Session = Depends(get_db)):
    """Names only, so anyone who uploads can share with a department of their organization."""
    return [DepartmentOut(id=d.id, name=d.name) for d in repo.list_departments(db, ctx.org.id)]


@router.get("/{doc_id}", response_model=DocumentOut)
def get_document(doc_id: str, ctx: AuthContext = Depends(require("ai:use")), db: Session = Depends(get_db)):
    return _out(db, ctx, [documents.get_document(db, ctx.actor_ctx(), ctx.membership.department_id, doc_id)])[0]


@router.get("/{doc_id}/download")
def download(doc_id: str, ctx: AuthContext = Depends(require("ai:use")), db: Session = Depends(get_db)):
    doc = documents.get_document(db, ctx.actor_ctx(), ctx.membership.department_id, doc_id)
    data = documents.read_original(doc)
    audit.record("documents.download", "success", ctx.actor(), resource_type="document", resource_id=doc.id)
    fallback = "".join(ch if ch.isascii() and ch.isalnum() or ch in "._-" else "_" for ch in doc.original_filename)
    disposition = f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(doc.original_filename)}"
    return Response(content=data, media_type=MEDIA[doc.file_type],
                    headers={"Content-Disposition": disposition, "Cache-Control": "no-store"})


@router.patch("/{doc_id}", response_model=DocumentOut)
def update(doc_id: str, body: DocumentUpdateIn, ctx: AuthContext = Depends(require("documents:upload")),
           db: Session = Depends(get_db)):
    doc = documents.update(db, ctx.actor_ctx(), ctx.membership.department_id, doc_id, title=body.title,
                           classification=body.classification, visibility=body.visibility,
                           new_department_id=body.department_id,
                           set_department="department_id" in body.model_fields_set)
    return _out(db, ctx, [doc])[0]


@router.delete("/{doc_id}", response_model=Message)
def delete(doc_id: str, ctx: AuthContext = Depends(require("documents:upload")), db: Session = Depends(get_db)):
    documents.delete(db, ctx.actor_ctx(), ctx.membership.department_id, doc_id)
    return Message()
