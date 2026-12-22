"""Business datasets (phase 4): intake of CSV / Excel tables, type inference, storage and access.

Security properties:
- The real type is detected from the content: XLSX must be a ZIP with a workbook and no macros
  (``vbaProject.bin``); CSV must be text without NUL bytes. Excel is read with openpyxl in
  read-only, values-only mode: formulas are never evaluated (the cached value is used) and
  external links are not loaded; openpyxl parses XML through defusedxml.
- Limits against decompression bombs, oversized tables and oversized cells.
- The original file is stored encrypted (AES-256-GCM), bound to the dataset id, and never modified.
- Column names chosen by users are display labels only; SQL only ever sees generated keys (c0, c1...).
- Access: same organization AND (visibility rule OR uploader OR datasets:manage).
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import secrets
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import Select, and_, insert, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt_bytes, encrypt_bytes
from app.core.errors import AppError, forbidden, not_found
from app.models import Dataset, DatasetRow
from app.services import audit
from app.services.documents import CLASSIFICATION_ORDER, Rejected, _storage_path, _validate_placement, safe_filename
from app.services.organizations import ActorCtx

XLSX_MAX_UNCOMPRESSED = 150 * 1_048_576
XLSX_MAX_ENTRIES = 5000
MAX_CELL_CHARS = 1000
INSERT_BATCH = 2000
COLUMN_KEY = re.compile(r"^c\d{1,3}$")


# ---------------------------------------------------------------- reading tables

def sniff_type(data: bytes, filename: str) -> str:
    ext = Path(filename).suffix.lower().lstrip(".")
    if data.startswith(b"PK\x03\x04"):
        if ext != "xlsx":
            raise Rejected("type_mismatch", "La extensión del archivo no coincide con su contenido.")
        return "xlsx"
    if ext == "csv":
        if b"\x00" in data[:1_048_576]:
            raise Rejected("invalid_text", "El archivo CSV contiene datos binarios.")
        return "csv"
    if ext in ("xls", "xlsm", "xlsb"):
        raise Rejected("unsupported_type", "Guarde el libro como .xlsx (sin macros) o como CSV.")
    raise Rejected("unsupported_type", "Tipo de archivo no admitido. Use CSV o Excel (.xlsx).")


def _decode_text(data: bytes) -> str:
    # Excel on Spanish-language Windows saves CSV as Windows-1252; everything else is UTF-8.
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _read_csv(data: bytes) -> list[list[object]]:
    text = _decode_text(data)
    sample = text[:65536]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        first = sample.split("\n", 1)[0]
        delimiter = max(",;\t|", key=first.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    return _bounded(reader)


def _read_xlsx(data: bytes) -> tuple[list[list[object]], str]:
    from openpyxl import load_workbook  # local import: only needed for Excel uploads

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if len(infos) > XLSX_MAX_ENTRIES or sum(i.file_size for i in infos) > XLSX_MAX_UNCOMPRESSED:
                raise Rejected("unsafe_file", "El libro de Excel es sospechoso (demasiado grande al descomprimir).")
            names = {i.filename.lower() for i in infos}
            if "xl/workbook.xml" not in names:
                raise Rejected("unsupported_type", "El archivo no es un libro de Excel válido.")
            if any(n.endswith("vbaproject.bin") for n in names):
                raise Rejected("macros_not_allowed", "El libro contiene macros. Guárdelo como .xlsx sin macros.")
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    except Rejected:
        raise
    except Exception:
        raise Rejected("unreadable_file", "No se pudo leer el libro de Excel.") from None
    try:
        ws = next((s for s in wb.worksheets if getattr(s, "sheet_state", "visible") == "visible"), None)
        if ws is None:
            raise Rejected("empty_file", "El libro no tiene hojas visibles.")
        rows = _bounded(ws.iter_rows(values_only=True))
        return rows, str(ws.title)[:100]
    finally:
        wb.close()


def _bounded(rows) -> list[list[object]]:
    s = get_settings()
    out: list[list[object]] = []
    for row in rows:
        if len(out) > s.max_dataset_rows:  # header + max rows
            raise Rejected("too_many_rows", f"La tabla supera el máximo de {s.max_dataset_rows:,} filas.")
        values = list(row)
        while values and (values[-1] is None or values[-1] == ""):
            values.pop()
        if len(values) > s.max_dataset_columns:
            raise Rejected("too_many_columns", f"La tabla supera el máximo de {s.max_dataset_columns} columnas.")
        out.append(values)
    while out and not out[-1]:
        out.pop()
    return out


# ---------------------------------------------------------------- type inference

def _clean_cell(v: object) -> object:
    if v is None:
        return None
    if isinstance(v, str):
        v = "".join(ch for ch in unicodedata.normalize("NFC", v) if ch in "\t" or unicodedata.category(ch)[0] != "C")
        v = v.strip()
        return v[:MAX_CELL_CHARS] if v else None
    return v


NUM_CHARS = re.compile(r"^[+-]?\(?[\d.,]+\)?$")


def _decimal_separator(samples: list[str]) -> str:
    """Decide per column whether ',' or '.' is the decimal mark. Groups of exactly three digits
    after a single kind of separator (1.234 / 1,234) are read as thousands, as is usual in Colombia."""
    for s in samples:
        if "," in s and "." in s:
            return "," if s.rfind(",") > s.rfind(".") else "."
    for s in samples:
        if s.count(",") > 1:
            return "."
        if s.count(".") > 1:
            return ","
    for s in samples:
        if re.search(r",(\d{1,2}|\d{4,})\)?$", s):
            return ","
        if re.search(r"\.(\d{1,2}|\d{4,})\)?$", s):
            return "."
    return ","  # only single thousand groups seen (1.234 / 1,234): read as thousands either way


def _strip_number(s: str) -> str | None:
    s = s.replace("\u00a0", "").replace(" ", "")
    for sym in ("$", "€", "COP", "USD", "EUR"):
        s = s.replace(sym, "")
    return s if NUM_CHARS.match(s) and any(ch.isdigit() for ch in s) else None


def _parse_number(raw: str, dec: str) -> Decimal | None:
    s = _strip_number(raw)
    if s is None:
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    thousands = "." if dec == "," else ","
    if dec in s and s.count(dec) > 1:
        return None
    s = s.replace(thousands, "").replace(dec, ".")
    try:
        n = Decimal(s)
    except InvalidOperation:
        return None
    return -n if neg else n


DATE_PATTERNS = [
    (re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?$"), "ymd"),
    (re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})(?: .*)?$"), "ymd"),
    (re.compile(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?: .*)?$"), "dmy"),
]


def _parse_date(raw: str, month_first: bool = False) -> date | None:
    for rx, order in DATE_PATTERNS:
        m = rx.match(raw)
        if not m:
            continue
        a, b, c = (int(x) for x in m.groups())
        try:
            if order == "ymd":
                return date(a, b, c)
            return date(c, a, b) if month_first else date(c, b, a)
        except ValueError:
            return None
    return None


@dataclass
class Column:
    key: str
    name: str
    type: str = "text"
    empty: int = 0
    month_first: bool = False
    dec: str = ","
    values: list = field(default_factory=list, repr=False)


def _header_names(header: list[object], width: int) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for i in range(width):
        raw = _clean_cell(header[i]) if i < len(header) else None
        base = str(raw)[:95] if raw is not None else f"Columna {i + 1}"
        name, n = base, 2
        while name.lower() in seen:
            name, n = f"{base} ({n})", n + 1
        seen.add(name.lower())
        names.append(name)
    return names


def _is_number(v: object) -> bool:
    return isinstance(v, (int, float, Decimal)) and not isinstance(v, bool)


def _infer_type(col: Column, present: list[object]) -> None:
    """Number if every value is a number; date if every value is a date; text otherwise."""
    if not present:
        return
    if all(isinstance(v, date) for v in present):  # datetime is a date subclass
        col.type = "date"
        return
    if all(_is_number(v) for v in present):
        col.type = "number"
        return
    pairs = [(v, v if isinstance(v, str) else str(v)) for v in present]
    stripped = [_strip_number(s) for _, s in pairs]
    if all(s is not None for s in stripped):
        col.dec = _decimal_separator([s for s in stripped[:5000] if s])
        if all(_is_number(v) or _parse_number(s, col.dec) is not None for v, s in pairs):
            col.type = "number"
            return
    for month_first in (False, True):
        if all(isinstance(v, date) or _parse_date(s, month_first) is not None for v, s in pairs):
            col.type, col.month_first = "date", month_first
            return


def infer(rows: list[list[object]]) -> tuple[list[Column], list[dict]]:
    if len(rows) < 2:
        raise Rejected("empty_file", "La tabla debe tener una fila de encabezados y al menos una fila de datos.")
    width = max(len(r) for r in rows)
    if width == 0:
        raise Rejected("empty_file", "La tabla está vacía.")
    cols = [Column(key=f"c{i}", name=n) for i, n in enumerate(_header_names(rows[0], width))]
    body = [[_clean_cell(r[i]) if i < len(r) else None for i in range(width)] for r in rows[1:]]
    body = [r for r in body if any(v is not None for v in r)]
    if not body:
        raise Rejected("empty_file", "La tabla no tiene filas con datos.")

    for i, col in enumerate(cols):
        present = [r[i] for r in body if r[i] is not None]
        col.empty = len(body) - len(present)
        _infer_type(col, present)

    records = []
    for r in body:
        rec: dict[str, object] = {}
        for i, col in enumerate(cols):
            v = r[i]
            if v is None:
                continue
            rec[col.key] = _convert(v, col)
        records.append(rec)
    return cols, records


def _convert(v: object, col: Column) -> object:
    if col.type == "number":
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, (int, float)):
            return v
        n = v if isinstance(v, Decimal) else _parse_number(str(v), col.dec)
        return int(n) if n == n.to_integral_value() and abs(n) < 2**53 else float(n)
    if col.type == "date":
        if isinstance(v, datetime):
            return v.date().isoformat()
        if isinstance(v, date):
            return v.isoformat()
        d = _parse_date(str(v), col.month_first)
        return d.isoformat() if d else None
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


# ---------------------------------------------------------------- access

def access_filter(ctx: ActorCtx, department_id: str | None):
    cond = Dataset.organization_id == ctx.org_id
    if "datasets:manage" in ctx.permissions:
        return cond
    rules = [Dataset.visibility == "organization", Dataset.uploaded_by == ctx.user_id]
    if department_id:
        rules.append(and_(Dataset.visibility == "department", Dataset.department_id == department_id))
    return and_(cond, or_(*rules))


def visible_datasets(ctx: ActorCtx, department_id: str | None) -> Select:
    return select(Dataset).where(access_filter(ctx, department_id))


def get_dataset(db: Session, ctx: ActorCtx, department_id: str | None, dataset_id: str) -> Dataset:
    ds = db.scalar(visible_datasets(ctx, department_id).where(Dataset.id == dataset_id))
    if ds is None:
        raise not_found("Conjunto de datos")
    return ds


def can_edit(ctx: ActorCtx, ds: Dataset) -> bool:
    return ds.uploaded_by == ctx.user_id or "datasets:manage" in ctx.permissions


def column_map(ds: Dataset) -> dict[str, dict]:
    return {c["key"]: c for c in ds.columns}


# ---------------------------------------------------------------- storage

def _aad(ds: Dataset) -> str:
    return f"dataset:{ds.organization_id}:{ds.id}"


def read_original(ds: Dataset) -> bytes:
    return decrypt_bytes(_storage_path(ds.organization_id, ds.storage_key).read_bytes(), _aad(ds))


# ---------------------------------------------------------------- operations

def upload(db: Session, ctx: ActorCtx, filename: str, data: bytes, title: str | None, description: str | None,
           classification: str, visibility: str, department_id: str | None) -> Dataset:
    if not data:
        raise Rejected("empty_file", "El archivo está vacío.")
    if len(data) > get_settings().max_upload_bytes:
        raise AppError(413, "payload_too_large", "El archivo supera el tamaño máximo permitido.")
    name = safe_filename(filename)
    file_type = sniff_type(data, name)
    department_id = _validate_placement(db, ctx, classification, visibility, department_id)
    if file_type == "xlsx":
        rows, sheet = _read_xlsx(data)
    else:
        rows, sheet = _read_csv(data), None
    cols, records = infer(rows)

    ds = Dataset(organization_id=ctx.org_id, uploaded_by=ctx.user_id,
                 title=(title or Path(name).stem).strip()[:200] or "Datos",
                 description=(description or "").strip()[:1000] or None, original_filename=name,
                 file_type=file_type, sheet_name=sheet, size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                 storage_key=secrets.token_hex(32), classification=classification, visibility=visibility,
                 department_id=department_id, row_count=len(records),
                 columns=[{"key": c.key, "name": c.name, "type": c.type, "empty": c.empty} for c in cols])
    db.add(ds)
    db.flush()
    path = _storage_path(ctx.org_id, ds.storage_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encrypt_bytes(data, _aad(ds)))
    try:
        for start in range(0, len(records), INSERT_BATCH):
            batch = records[start:start + INSERT_BATCH]
            db.execute(insert(DatasetRow), [{"organization_id": ctx.org_id, "dataset_id": ds.id,
                                             "row_num": start + i, "data": rec} for i, rec in enumerate(batch)])
        db.commit()
    except Exception:
        db.rollback()
        path.unlink(missing_ok=True)
        raise
    audit.record("datasets.upload", "success", ctx.actor(), resource_type="dataset", resource_id=ds.id,
                 details={"type": file_type, "size": len(data), "rows": len(records), "columns": len(cols),
                          "classification": classification, "visibility": visibility})
    return ds


def preview(db: Session, ds: Dataset, limit: int = 50) -> list[dict]:
    q = (select(DatasetRow.data).where(DatasetRow.dataset_id == ds.id, DatasetRow.organization_id == ds.organization_id)
         .order_by(DatasetRow.row_num).limit(max(1, min(limit, 200))))
    return list(db.scalars(q))


def update(db: Session, ctx: ActorCtx, department_id: str | None, dataset_id: str, *, title: str | None,
           description: str | None, classification: str | None, visibility: str | None,
           new_department_id: str | None, set_department: bool, column_names: dict[str, str] | None) -> Dataset:
    ds = get_dataset(db, ctx, department_id, dataset_id)
    if not can_edit(ctx, ds):
        audit.record("datasets.update", "denied", ctx.actor(), resource_type="dataset", resource_id=ds.id)
        raise forbidden("Solo quien subió los datos o un gestor de datos puede modificarlos.")
    vis = visibility or ds.visibility
    cls = classification or ds.classification
    if cls not in CLASSIFICATION_ORDER:
        raise Rejected("invalid_classification", "Clasificación no válida.")
    dep = new_department_id if set_department else ds.department_id
    ds.department_id = _validate_placement(db, ctx, cls, vis, dep)
    ds.visibility, ds.classification = vis, cls
    if title:
        ds.title = title.strip()[:200]
    if description is not None:
        ds.description = description.strip()[:1000] or None
    if column_names:
        cols = [dict(c) for c in ds.columns]
        known = {c["key"] for c in cols}
        if not set(column_names) <= known:
            raise Rejected("invalid_column", "Columna desconocida.")
        for c in cols:
            if c["key"] in column_names:
                new = str(_clean_cell(column_names[c["key"]]) or "").strip()[:100]
                if new:
                    c["name"] = new
        lowered = [c["name"].lower() for c in cols]
        if len(set(lowered)) != len(lowered):
            raise Rejected("duplicate_column", "Dos columnas no pueden tener el mismo nombre.")
        ds.columns = cols
    db.commit()
    audit.record("datasets.update", "success", ctx.actor(), resource_type="dataset", resource_id=ds.id,
                 details={"classification": cls, "visibility": vis})
    return ds


def delete(db: Session, ctx: ActorCtx, department_id: str | None, dataset_id: str) -> None:
    ds = get_dataset(db, ctx, department_id, dataset_id)
    if not can_edit(ctx, ds):
        audit.record("datasets.delete", "denied", ctx.actor(), resource_type="dataset", resource_id=ds.id)
        raise forbidden("Solo quien subió los datos o un gestor de datos puede eliminarlos.")
    path = _storage_path(ds.organization_id, ds.storage_key)
    details = {"title": ds.title, "sha256": ds.sha256, "rows": ds.row_count}
    db.delete(ds)
    db.commit()
    path.unlink(missing_ok=True)
    audit.record("datasets.delete", "success", ctx.actor(), resource_type="dataset", resource_id=dataset_id,
                 details=details)
