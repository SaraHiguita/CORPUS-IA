"""Document intake, text extraction, storage and access control (phase 3).

Security properties:
- The real type is detected from the file content, never trusted from the name or the
  browser-declared MIME type. Only PDF, DOCX and UTF-8 text are accepted.
- Nothing in a document is executed: PDFs are read with pypdf (no JavaScript, no forms),
  DOCX is read as ZIP + XML with defusedxml (no entities, no external resources), with
  limits against decompression bombs.
- The original is stored encrypted (AES-256-GCM) under a random name outside the web root,
  bound to its document id, and is never modified.
- Access: same organization AND (visibility rule OR uploader OR documents:manage).
"""

from __future__ import annotations

import hashlib
import io
import re
import secrets
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import Path

from defusedxml import ElementTree as SafeET
from pypdf import PdfReader
from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt_bytes, encrypt_bytes
from app.core.errors import AppError, forbidden, not_found
from app.models import Document, DocumentChunk
from app.repositories import identity as repo
from app.services import audit
from app.services.organizations import ActorCtx

CHUNK_CHARS = 1400
DOCX_MAX_UNCOMPRESSED = 60 * 1_048_576
DOCX_MAX_ENTRIES = 2000
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
CLASSIFICATION_ORDER = ("publico", "interno", "confidencial", "restringido")


class Rejected(AppError):
    def __init__(self, code: str, message: str):
        super().__init__(400, code, message)


@dataclass
class Extracted:
    pages: list[tuple[int | None, str]]  # (page number or None, text)
    page_count: int | None


# ---------------------------------------------------------------- type detection

def sniff_type(data: bytes, filename: str) -> str:
    ext = Path(filename).suffix.lower().lstrip(".")
    if data.startswith(b"%PDF-"):
        if ext != "pdf":
            raise Rejected("type_mismatch", "La extensión del archivo no coincide con su contenido.")
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        if ext != "docx":
            raise Rejected("type_mismatch", "La extensión del archivo no coincide con su contenido.")
        return "docx"
    if ext in ("txt", "md", "csv"):
        if b"\x00" in data:
            raise Rejected("invalid_text", "El archivo de texto contiene datos binarios.")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise Rejected("invalid_text", "El archivo de texto debe estar en UTF-8.") from None
        return ext
    raise Rejected("unsupported_type", "Tipo de archivo no admitido. Use PDF, DOCX, TXT, MD o CSV.")


def safe_filename(name: str) -> str:
    """Display-only name: no path parts, no control characters, bounded length."""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = unicodedata.normalize("NFC", name)
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C").strip(" .")
    return (name or "documento")[:200]


# ---------------------------------------------------------------- extraction

def _extract_pdf(data: bytes) -> Extracted:
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise Rejected("encrypted_pdf", "El PDF está protegido con contraseña.")
        count = len(reader.pages)
        if count > get_settings().max_pdf_pages:
            raise Rejected("too_many_pages", "El PDF tiene demasiadas páginas.")
        pages = [(i + 1, (p.extract_text() or "")) for i, p in enumerate(reader.pages)]
    except Rejected:
        raise
    except Exception:
        raise Rejected("unreadable_file", "No se pudo leer el PDF.") from None
    return Extracted(pages, count)


def _extract_docx(data: bytes) -> Extracted:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if len(infos) > DOCX_MAX_ENTRIES or sum(i.file_size for i in infos) > DOCX_MAX_UNCOMPRESSED:
                raise Rejected("unsafe_file", "El archivo DOCX es sospechoso (demasiado grande al descomprimir).")
            if "word/document.xml" not in z.namelist():
                raise Rejected("unsupported_type", "El archivo no es un documento de Word válido.")
            xml = z.read("word/document.xml")
        root = SafeET.fromstring(xml, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except Rejected:
        raise
    except Exception:
        raise Rejected("unreadable_file", "No se pudo leer el documento de Word.") from None
    paragraphs = []
    for p in root.iter(f"{W_NS}p"):
        parts = []
        for node in p.iter():
            if node.tag == f"{W_NS}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{W_NS}tab":
                parts.append("\t")
        paragraphs.append("".join(parts))
    return Extracted([(None, "\n".join(paragraphs))], None)


def extract(file_type: str, data: bytes) -> Extracted:
    if file_type == "pdf":
        return _extract_pdf(data)
    if file_type == "docx":
        return _extract_docx(data)
    return Extracted([(None, data.decode("utf-8"))], None)


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def chunk(extracted: Extracted) -> list[tuple[int | None, str]]:
    """Split by paragraphs into ~CHUNK_CHARS pieces, never across PDF pages (keeps page citations exact)."""
    out: list[tuple[int | None, str]] = []
    for page, raw in extracted.pages:
        text = _normalize(raw)
        if not text:
            continue
        buf = ""
        for para in text.split("\n"):
            while len(para) > CHUNK_CHARS:  # a single huge paragraph
                if buf:
                    out.append((page, buf))
                    buf = ""
                out.append((page, para[:CHUNK_CHARS]))
                para = para[CHUNK_CHARS:]
            if len(buf) + len(para) + 1 > CHUNK_CHARS and buf:
                out.append((page, buf))
                buf = ""
            buf = f"{buf}\n{para}" if buf else para
        if buf.strip():
            out.append((page, buf))
    return out


# ---------------------------------------------------------------- storage

def _storage_path(org_id: str, storage_key: str) -> Path:
    base = get_settings().storage_dir.resolve()
    path = (base / org_id / f"{storage_key}.bin").resolve()
    if not path.is_relative_to(base):  # defense in depth: keys are generated, never user input
        raise AppError(500, "internal_error", "Ruta de almacenamiento inválida.")
    return path


def _aad(doc: Document) -> str:
    return f"document:{doc.organization_id}:{doc.id}"


def read_original(doc: Document) -> bytes:
    return decrypt_bytes(_storage_path(doc.organization_id, doc.storage_key).read_bytes(), _aad(doc))


# ---------------------------------------------------------------- access

def access_filter(ctx: ActorCtx, department_id: str | None):
    """SQL condition for documents this actor may see (organization filter included)."""
    cond = Document.organization_id == ctx.org_id
    if "documents:manage" in ctx.permissions:
        return cond
    rules = [Document.visibility == "organization", Document.uploaded_by == ctx.user_id]
    if department_id:
        rules.append(and_(Document.visibility == "department", Document.department_id == department_id))
    return and_(cond, or_(*rules))


def visible_documents(ctx: ActorCtx, department_id: str | None) -> Select:
    return select(Document).where(access_filter(ctx, department_id))


def get_document(db: Session, ctx: ActorCtx, department_id: str | None, doc_id: str) -> Document:
    doc = db.scalar(visible_documents(ctx, department_id).where(Document.id == doc_id))
    if doc is None:
        raise not_found("Documento")
    return doc


def _can_edit(ctx: ActorCtx, doc: Document) -> bool:
    return doc.uploaded_by == ctx.user_id or "documents:manage" in ctx.permissions


# ---------------------------------------------------------------- operations

def _validate_placement(db: Session, ctx: ActorCtx, classification: str, visibility: str,
                        department_id: str | None) -> str | None:
    if classification not in CLASSIFICATION_ORDER:
        raise Rejected("invalid_classification", "Clasificación no válida.")
    if visibility == "department":
        if not department_id or repo.get_department(db, ctx.org_id, department_id) is None:
            raise Rejected("invalid_department", "Seleccione un departamento de su organización.")
        return department_id
    return None


def upload(db: Session, ctx: ActorCtx, filename: str, data: bytes, title: str | None, classification: str,
           visibility: str, department_id: str | None) -> Document:
    if not data:
        raise Rejected("empty_file", "El archivo está vacío.")
    if len(data) > get_settings().max_upload_bytes:
        raise AppError(413, "payload_too_large", "El archivo supera el tamaño máximo permitido.")
    name = safe_filename(filename)
    file_type = sniff_type(data, name)
    department_id = _validate_placement(db, ctx, classification, visibility, department_id)
    extracted = extract(file_type, data)
    pieces = chunk(extracted)

    doc = Document(organization_id=ctx.org_id, uploaded_by=ctx.user_id,
                   title=(title or Path(name).stem).strip()[:200] or "Documento", original_filename=name,
                   file_type=file_type, size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                   storage_key=secrets.token_hex(32), classification=classification, visibility=visibility,
                   department_id=department_id, status="ready" if pieces else "no_text",
                   page_count=extracted.page_count, chunk_count=len(pieces))
    db.add(doc)
    db.flush()
    path = _storage_path(ctx.org_id, doc.storage_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encrypt_bytes(data, _aad(doc)))
    for i, (page, text) in enumerate(pieces):
        db.add(DocumentChunk(organization_id=ctx.org_id, document_id=doc.id, ordinal=i, page=page, text=text))
    try:
        db.commit()
    except Exception:
        db.rollback()
        path.unlink(missing_ok=True)
        raise
    audit.record("documents.upload", "success", ctx.actor(), resource_type="document", resource_id=doc.id,
                 details={"type": file_type, "size": len(data), "classification": classification,
                          "visibility": visibility, "chunks": len(pieces)})
    return doc


def update(db: Session, ctx: ActorCtx, department_id: str | None, doc_id: str, *, title: str | None,
           classification: str | None, visibility: str | None, new_department_id: str | None,
           set_department: bool) -> Document:
    doc = get_document(db, ctx, department_id, doc_id)
    if not _can_edit(ctx, doc):
        audit.record("documents.update", "denied", ctx.actor(), resource_type="document", resource_id=doc.id)
        raise forbidden("Solo quien subió el documento o un gestor de documentos puede modificarlo.")
    vis = visibility or doc.visibility
    dep = new_department_id if set_department else doc.department_id
    cls = classification or doc.classification
    doc.department_id = _validate_placement(db, ctx, cls, vis, dep)
    doc.visibility, doc.classification = vis, cls
    if title:
        doc.title = title.strip()[:200]
    db.commit()
    audit.record("documents.update", "success", ctx.actor(), resource_type="document", resource_id=doc.id,
                 details={"classification": cls, "visibility": vis})
    return doc


def delete(db: Session, ctx: ActorCtx, department_id: str | None, doc_id: str) -> None:
    doc = get_document(db, ctx, department_id, doc_id)
    if not _can_edit(ctx, doc):
        audit.record("documents.delete", "denied", ctx.actor(), resource_type="document", resource_id=doc.id)
        raise forbidden("Solo quien subió el documento o un gestor de documentos puede eliminarlo.")
    path = _storage_path(doc.organization_id, doc.storage_key)
    details = {"title": doc.title, "sha256": doc.sha256}
    db.delete(doc)
    db.commit()
    path.unlink(missing_ok=True)
    audit.record("documents.delete", "success", ctx.actor(), resource_type="document", resource_id=doc_id,
                 details=details)
