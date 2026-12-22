"""Encrypted backups of the database and the encrypted file storage (phase 8).

create   mysqldump (account ``corpus_backup``: read-only) is streamed, together with the storage
         files of the organizations present in the database and a manifest, into an AES-256-GCM
         container (``app.ops.container``) under ``BACKUP_DIR``. Nothing is written in plaintext.
         The file is made read-only and described by a sidecar ``.json`` (metadata only).
verify   A backup only counts as valid once it has been restored: the dump is loaded into the
         scratch database ``corpus_ai_restore`` (account ``corpus_restore``, which can touch nothing
         else), row counts are compared with the manifest, the audit chain of the restored copy is
         recomputed, every stored file is decrypted with the AAD taken from the restored rows and a
         sample of encrypted fields is decrypted. The scratch database is emptied afterwards.
restore  CLI only, with a confirmation phrase, with the application stopped. It verifies first, takes
         a safety backup of the current state, then replaces the database (account
         ``corpus_migrator``) and moves the current storage aside (never deletes it).
prune    Deletes expired backup files; the register row stays (status ``eliminada``).

Restoring also needs the field-encryption keys (``DATA_ENCRYPTION_KEYS``) that were active when the
data was written: they are NOT inside the backup and must be kept separately (see docs/RESPALDOS.md).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import socket
import stat
# subprocess: only the fixed MySQL client tools and alembic, with list arguments and no shell.
import subprocess  # nosec B404
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from typing import BinaryIO
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select, table, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import BACKEND_DIR, Settings, get_settings
from app.core.crypto import DecryptionError, decrypt_bytes
from app.core.security import utcnow
from app.db.session import get_sessionmaker, make_engine
from app.models import BackupRecord, Dataset, Document, MeetingFile, Organization
from app.ops import container
from app.services import audit
from app.services.audit import Actor

log = logging.getLogger("corpus.backup")

SYSTEM = Actor(actor_type="system")
DUMP_ENTRY = "database.sql"
MANIFEST_ENTRY = "manifest.json"
SUFFIX = ".cbk"
_DEFINER = re.compile(rb"/\*!5001[37] DEFINER=`[^`]*`@`[^`]*`(?: SQL SECURITY \w+)?\s*\*/ ?")
_INSERT = re.compile(rb"^INSERT INTO `([^`]+)` VALUES")
_CREATE = re.compile(rb"^CREATE TABLE `([^`]+)`")
_NAME_OK = re.compile(r"^[A-Za-z0-9._-]+$")
_STALE = timedelta(hours=6)


class BackupError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------------------------------- setup

def _settings() -> Settings:
    return get_settings()


def _key(s: Settings) -> bytes:
    if s.backup_encryption_key is None:
        raise BackupError("not_configured", "BACKUP_ENCRYPTION_KEY no está configurada (scripts/setup-backup.ps1).")
    return base64.b64decode(s.backup_encryption_key.get_secret_value())


def _bin(s: Settings, exe: str) -> Path:
    p = s.mysql_bin_dir / exe
    if not p.is_file():
        raise BackupError("tool_missing", f"No se encontró {exe} en {s.mysql_bin_dir}.")
    return p


def _backup_dir(s: Settings) -> Path:
    d = s.backup_dir
    d.mkdir(parents=True, exist_ok=True)
    return d


@contextlib.contextmanager
def _client_cnf(s: Settings, user: str | None, password) -> Iterator[Path]:
    """Temporary MySQL option file, so passwords never appear on a command line. It lives in the
    backup folder (owner-only ACL) and is removed right after use."""
    if not user or password is None:
        raise BackupError("not_configured", "La cuenta de MySQL para respaldos no está configurada.")
    pw = password.get_secret_value().replace("\\", "\\\\").replace('"', '\\"')
    path = _backup_dir(s) / f".client-{uuid.uuid4().hex}.cnf"
    body = (f'[client]\nuser="{user}"\npassword="{pw}"\nhost="{s.mysql_host}"\nport={s.mysql_port}\n'
            f'ssl-ca="{Path(s.mysql_ssl_ca).as_posix()}"\nssl-mode=VERIFY_CA\n')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body)
        yield path
    finally:
        path.unlink(missing_ok=True)


@contextlib.contextmanager
def _lock(s: Settings) -> Iterator[None]:
    path = _backup_dir(s) / ".lock"
    with contextlib.suppress(FileNotFoundError):
        if time.time() - path.stat().st_mtime > _STALE.total_seconds():
            path.unlink()
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise BackupError("busy", "Ya hay otra operación de respaldo en curso.") from None
    os.close(fd)
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


class _Stderr:
    """Drains a child's stderr in the background (so it cannot block) and keeps a short tail."""

    def __init__(self, stream: BinaryIO):
        self.tail = b""
        self._t = threading.Thread(target=self._run, args=(stream,), daemon=True)
        self._t.start()

    def _run(self, stream: BinaryIO) -> None:
        for line in stream:
            self.tail = (self.tail + line)[-2000:]

    def text(self) -> str:
        self._t.join(timeout=5)
        return self.tail.decode("utf-8", "replace").strip().splitlines()[-1][:300] if self.tail.strip() else ""


def _hidden_window() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


# ------------------------------------------------------------------------------------- the register

def _sidecar(path: Path) -> Path:
    return path.with_suffix(".json")


def _write_sidecar(rec: BackupRecord, path: Path) -> None:
    data = {k: getattr(rec, k) for k in ("id", "database_name", "filename", "status", "trigger", "size_bytes",
                                         "sha256", "key_fingerprint", "tables", "rows", "files", "error_code",
                                         "verify_details")}
    for k in ("created_at", "finished_at", "verified_at", "deleted_at"):
        v = getattr(rec, k)
        data[k] = v.isoformat() if v else None
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, _sidecar(path))


def _parse_dt(v: str | None):
    from datetime import datetime
    return datetime.fromisoformat(v) if v else None


def sync_register(db: Session) -> int:
    """Brings the register in line with the sidecars on disk (after a restore the database holds the
    register as it was when that backup was taken). Returns the number of rows changed."""
    s = _settings()
    changed = 0
    for side in sorted(_backup_dir(s).glob("*.json")):
        try:
            data = json.loads(side.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get("id"), str) or data.get("database_name") != s.active_database:
            continue
        rec = db.get(BackupRecord, data["id"])
        if rec is None:
            rec = BackupRecord(id=data["id"])
            db.add(rec)
        elif rec.status == data.get("status") and rec.verified_at == _parse_dt(data.get("verified_at")):
            continue
        for k in ("database_name", "filename", "status", "trigger", "size_bytes", "sha256", "key_fingerprint",
                  "tables", "rows", "files", "error_code", "verify_details"):
            setattr(rec, k, data.get(k))
        for k in ("created_at", "finished_at", "verified_at", "deleted_at"):
            setattr(rec, k, _parse_dt(data.get(k)))
        changed += 1
    db.commit()
    return changed


def _save(db: Session, rec: BackupRecord, path: Path | None) -> None:
    db.commit()
    if path is not None and path.exists():
        _write_sidecar(rec, path)


def _path_of(rec: BackupRecord) -> Path:
    if not _NAME_OK.match(rec.filename) or not rec.filename.endswith(SUFFIX):
        raise BackupError("invalid_reference", "Nombre de respaldo inválido.")
    return _backup_dir(_settings()) / rec.filename


def _mark_interrupted(db: Session) -> None:
    for rec in db.scalars(select(BackupRecord).where(BackupRecord.status == "en_curso",
                                                     BackupRecord.created_at < utcnow() - _STALE)):
        rec.status, rec.error_code, rec.finished_at = "fallida", "interrupted", utcnow()
    db.commit()


# ------------------------------------------------------------------------------------------- create

class _Hashing:
    def __init__(self, f: BinaryIO):
        self.f, self.h, self.n = f, hashlib.sha256(), 0

    def write(self, b: bytes) -> None:
        self.f.write(b)
        self.h.update(b)
        self.n += len(b)


def _dump_blocks(s: Settings, cnf: Path, database: str, counts: dict[str, int], errors: list[str]) -> Iterator[bytes]:
    cmd = [str(_bin(s, "mysqldump.exe")), f"--defaults-extra-file={cnf}", "--single-transaction",
           "--skip-extended-insert", "--skip-add-locks", "--skip-comments", "--no-tablespaces",
           "--set-gtid-purged=OFF", "--hex-blob", "--triggers", "--default-character-set=utf8mb4",
           "--no-create-db", database]
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,  # noqa: S603  # nosec B603
                            **_hidden_window())
    err = _Stderr(proc.stderr)
    buf = bytearray()
    try:
        for line in proc.stdout:
            line = _DEFINER.sub(b"", line)
            m = _INSERT.match(line)
            if m:
                t = m.group(1).decode()
                counts[t] = counts.get(t, 0) + 1
            else:
                m = _CREATE.match(line)
                if m:
                    counts.setdefault(m.group(1).decode(), 0)
            buf += line
            if len(buf) >= container.CHUNK:
                yield bytes(buf)
                buf.clear()
        if buf:
            yield bytes(buf)
    finally:
        rc = proc.wait()
        if rc != 0:
            errors.append(err.text() or f"mysqldump exit {rc}")


def _storage_files(s: Settings, org_ids: set[str]) -> Iterator[tuple[str, Path]]:
    base = s.storage_dir.resolve()
    if not base.is_dir():
        return
    for org_dir in sorted(base.iterdir()):
        if not org_dir.is_dir() or org_dir.is_symlink() or org_dir.name not in org_ids:
            continue
        for p in sorted(org_dir.rglob("*.bin")):
            if p.is_symlink() or not p.is_file() or not p.resolve().is_relative_to(base):
                continue
            yield "storage/" + p.relative_to(base).as_posix(), p


def _file_blocks(p: Path) -> Iterator[bytes]:
    with p.open("rb") as f:
        while block := f.read(container.CHUNK):
            yield block


def _alembic_revision(db: Session) -> str | None:
    try:
        return db.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
    except Exception:  # noqa: BLE001 - informational only
        db.rollback()
        return None


def create(trigger: str = "manual", *, verify_after: bool = True) -> BackupRecord:
    """Creates an encrypted backup of the active database and storage. With ``verify_after`` the
    backup is restored into the scratch database right away (recommended: an unverified copy does not
    count as a backup)."""
    s = _settings()
    key = _key(s)
    db = get_sessionmaker()()
    try:
        with _lock(s):
            _mark_interrupted(db)
            now = utcnow()
            rec = BackupRecord(id=str(uuid.uuid4()), created_at=now, database_name=s.active_database,
                               status="en_curso", trigger=trigger, key_fingerprint=container.fingerprint(key),
                               filename=f"corpus-{s.active_database}-{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}{SUFFIX}")
            db.add(rec)
            db.commit()
            final = _backup_dir(s) / rec.filename
            part = final.with_suffix(".part")
            t0 = time.monotonic()
            try:
                org_ids = set(db.scalars(select(Organization.id)))
                revision = _alembic_revision(db)
                counts: dict[str, int] = {}
                errors: list[str] = []
                entries: dict[str, dict] = {}
                with part.open("xb") as raw:
                    out = _Hashing(raw)
                    arc = container.ArchiveWriter(out, key)  # type: ignore[arg-type]
                    with _client_cnf(s, s.mysql_backup_user, s.mysql_backup_password) as cnf:
                        size, digest = arc.add(DUMP_ENTRY, _dump_blocks(s, cnf, s.active_database, counts, errors))
                    if errors:
                        raise BackupError("dump_failed", errors[0])
                    if not counts:
                        raise BackupError("dump_failed", "El volcado no contiene tablas.")
                    entries[DUMP_ENTRY] = {"size": size, "sha256": digest}
                    for name, p in _storage_files(s, org_ids):
                        size, digest = arc.add(name, _file_blocks(p))
                        entries[name] = {"size": size, "sha256": digest}
                    manifest = {
                        "format": 1, "app": "CORPUS AI", "backup_id": rec.id, "created_at": now.isoformat(),
                        "database": s.active_database, "alembic_revision": revision, "tables": counts,
                        "files": len(entries) - 1, "entries": entries,
                        "data_key_ids": sorted(s.keyring()),   # ids only: the keys are not in the backup
                    }
                    arc.add(MANIFEST_ENTRY, iter([json.dumps(manifest, ensure_ascii=False).encode()]))
                    arc.close()
                    raw.flush()
                    os.fsync(raw.fileno())
                os.replace(part, final)
                os.chmod(final, stat.S_IREAD)        # protection against accidental deletion/overwrite
                rec.status, rec.finished_at = "creada", utcnow()
                rec.size_bytes, rec.sha256 = out.n, out.h.hexdigest()
                rec.tables, rec.rows, rec.files = len(counts), sum(counts.values()), len(entries) - 1
                _save(db, rec, final)
                audit.record("backup.create", "success", SYSTEM, resource_type="backup", resource_id=rec.id,
                             details={"trigger": trigger, "tables": rec.tables, "rows": rec.rows, "files": rec.files,
                                      "bytes": rec.size_bytes, "seconds": round(time.monotonic() - t0, 1)})
            except Exception as exc:
                part.unlink(missing_ok=True)
                db.rollback()
                rec = db.get(BackupRecord, rec.id)
                rec.status, rec.finished_at = "fallida", utcnow()
                rec.error_code = exc.code if isinstance(exc, BackupError) else "internal_error"
                db.commit()
                log.error("backup failed id=%s code=%s", rec.id, rec.error_code)
                audit.record("backup.create", "failure", SYSTEM, resource_type="backup", resource_id=rec.id,
                             details={"trigger": trigger, "error": rec.error_code})
                audit.security_event("backup.failed", "high", details={"backup_id": rec.id, "error": rec.error_code})
                raise
        if verify_after:
            return verify(rec.id)
        return rec
    finally:
        db.close()


# ------------------------------------------------------------------------------------------- verify

def _expected_files(rs: Session) -> dict[str, str]:
    """storage entry name -> AAD, from the rows of a (restored) database."""
    out: dict[str, str] = {}
    for d in rs.scalars(select(Document)):
        out[f"storage/{d.organization_id}/{d.storage_key}.bin"] = f"document:{d.organization_id}:{d.id}"
    for ds in rs.scalars(select(Dataset)):
        out[f"storage/{ds.organization_id}/{ds.storage_key}.bin"] = f"dataset:{ds.organization_id}:{ds.id}"
    for f in rs.scalars(select(MeetingFile).where(MeetingFile.purged_at.is_(None))):
        base = f"meeting-file:{f.organization_id}:{f.meeting_id}:{f.id}"
        if f.kind == "captura":
            for i in range(len(f.chunks or [])):
                out[f"storage/{f.organization_id}/meetings/{f.storage_key}.{i}.bin"] = f"{base}:{i}"
        else:
            out[f"storage/{f.organization_id}/meetings/{f.storage_key}.bin"] = base
    return out


def _sample_fields(rs: Session) -> int:
    """Decrypts a sample of encrypted columns of the restored copy (needs the same data keys)."""
    from app.models import Conversation, Meeting
    from app.services import chat, meetings
    n = 0
    for m in rs.scalars(select(Meeting).limit(25)):
        meetings.title_of(m)
        n += 1
    for c in rs.scalars(select(Conversation).where(Conversation.title_enc.is_not(None)).limit(25)):
        chat.title_of(c)
        n += 1
    return n


def _reset_scratch(s: Settings) -> None:
    target = s.mysql_restore_database
    if target in (s.mysql_database, s.mysql_test_database) or not _NAME_OK.match(target):
        raise BackupError("not_configured", "La base de restauración de prueba no puede ser una base de la aplicación.")
    eng = make_engine("restore", target)
    try:
        with eng.begin() as c:
            c.execute(text(f"DROP DATABASE IF EXISTS `{target}`"))
            c.execute(text(f"CREATE DATABASE `{target}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"))
    finally:
        eng.dispose()


def _load_sql(s: Settings, cnf: Path, database: str, blocks: Iterator[bytes]) -> None:
    cmd = [str(_bin(s, "mysql.exe")), f"--defaults-extra-file={cnf}", "--default-character-set=utf8mb4",
           "--binary-mode", f"--database={database}"]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,  # noqa: S603  # nosec B603
                            **_hidden_window())
    err = _Stderr(proc.stderr)
    try:
        for b in blocks:
            proc.stdin.write(b)
        proc.stdin.close()
    except BrokenPipeError:
        pass
    except BaseException:
        proc.kill()
        raise
    rc = proc.wait()
    if rc != 0:
        raise BackupError("load_failed", err.text() or f"mysql exit {rc}")


def _table_counts(rs: Session, tables: list[str]) -> dict[str, int]:
    existing = set(rs.scalars(text("SELECT table_name FROM information_schema.tables "
                                   "WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE'")))
    out = {}
    for t in tables:
        if not _NAME_OK.match(t) or t not in existing:
            raise BackupError("count_mismatch", "Una tabla del manifiesto no existe en la copia restaurada.")
        out[t] = rs.execute(select(func.count()).select_from(table(t))).scalar_one()   # identifier quoted by the dialect
    return out


def check_container(path: Path, s: Settings | None = None, *, scratch: bool = True) -> dict:
    """Restores ``path`` into the scratch database and checks it. Returns the details; raises
    BackupError on any failure. The scratch database is emptied in every case."""
    s = s or _settings()
    key = _key(s)
    t0 = time.monotonic()
    details: dict = {}
    eng = None
    _reset_scratch(s)
    try:
        with path.open("rb") as f:
            it = container.entries(f, key)
            first = next(it, None)
            if first is None or first.name != DUMP_ENTRY:
                raise BackupError("manifest_invalid", "El respaldo no empieza por el volcado de la base de datos.")
            dump_counts: dict[str, int] = {}

            def counted(blocks: Iterator[bytes]) -> Iterator[bytes]:
                carry = b""
                for b in blocks:
                    lines = (carry + b).split(b"\n")
                    carry = lines.pop()          # a line cut by the block boundary waits for the next block
                    for line in lines:
                        m = _INSERT.match(line)
                        if m:
                            t = m.group(1).decode()
                            dump_counts[t] = dump_counts.get(t, 0) + 1
                    yield b
                m = _INSERT.match(carry)
                if m:
                    dump_counts[m.group(1).decode()] = dump_counts.get(m.group(1).decode(), 0) + 1

            with _client_cnf(s, s.mysql_restore_user, s.mysql_restore_password) as cnf:
                _load_sql(s, cnf, s.mysql_restore_database, counted(first.blocks()))
            seen = {DUMP_ENTRY: {"size": first.size, "sha256": first.sha256}}

            eng = make_engine("restore", s.mysql_restore_database)
            rs = sessionmaker(bind=eng, autoflush=False)()
            expected = _expected_files(rs)
            decrypted, orphans, manifest = 0, 0, None
            limit = max(s.max_media_bytes, s.max_upload_bytes) + 4096
            for e in it:
                if e.name == MANIFEST_ENTRY:
                    manifest = json.loads(e.read_all(5_000_000))
                    seen[e.name] = None
                    continue
                if not e.name.startswith("storage/"):
                    raise BackupError("manifest_invalid", "Entrada desconocida en el respaldo.")
                aad = expected.get(e.name)
                if aad is None:
                    e.drain()
                    orphans += 1
                else:
                    try:
                        decrypt_bytes(e.read_all(limit), aad)
                    except DecryptionError:
                        raise BackupError("file_undecryptable", "Un archivo del respaldo no se puede descifrar "
                                          "con su registro restaurado.") from None
                    decrypted += 1
                seen[e.name] = {"size": e.size, "sha256": e.sha256}
            if not isinstance(manifest, dict) or manifest.get("format") != 1:
                raise BackupError("manifest_invalid", "El respaldo no tiene un manifiesto válido.")
            for name, meta in manifest.get("entries", {}).items():
                if seen.get(name) != meta:
                    raise BackupError("manifest_mismatch", "El contenido no coincide con el manifiesto.")
            if set(seen) - {MANIFEST_ENTRY} != set(manifest.get("entries", {})):
                raise BackupError("manifest_mismatch", "El contenido no coincide con el manifiesto.")
            missing = [n for n in expected if n not in seen]
            if missing:
                raise BackupError("missing_files", f"Faltan {len(missing)} archivos referenciados por la base de datos.")
            tables = manifest.get("tables", {})
            if {k: v for k, v in dump_counts.items() if v} != {k: v for k, v in tables.items() if v}:
                raise BackupError("count_mismatch", "El volcado no coincide con el manifiesto.")
            restored = _table_counts(rs, sorted(tables))
            if restored != tables:
                bad = sorted(t for t in tables if restored.get(t) != tables[t])
                raise BackupError("count_mismatch", f"Filas restauradas distintas en: {', '.join(bad[:5])}")
            ok, broken = audit.verify_audit_chain(rs)
            if not ok:
                raise BackupError("audit_chain_broken", f"La cadena de auditoría restaurada falla en el registro {broken}.")
            try:
                fields = _sample_fields(rs)
            except DecryptionError:
                raise BackupError("field_undecryptable", "Los campos cifrados no se pueden descifrar con las claves "
                                  "actuales (DATA_ENCRYPTION_KEYS).") from None
            rs.close()
            details = {"tables": len(tables), "rows": sum(tables.values()), "files_decrypted": decrypted,
                       "orphan_files": orphans, "fields_decrypted": fields, "audit_chain": "integra",
                       "audit_rows": tables.get("audit_logs", 0), "alembic_revision": manifest.get("alembic_revision"),
                       "seconds": round(time.monotonic() - t0, 1)}
    except container.ContainerError as exc:
        raise BackupError("container_invalid", f"El archivo de respaldo no es válido: {exc}") from None
    finally:
        if eng is not None:
            eng.dispose()
        if scratch:
            with contextlib.suppress(Exception):
                _reset_scratch(s)
    return details


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def verify(backup_id: str) -> BackupRecord:
    s = _settings()
    db = get_sessionmaker()()
    try:
        rec = db.get(BackupRecord, backup_id)
        if rec is None or rec.status in ("en_curso", "eliminada"):
            raise BackupError("not_found", "Respaldo no encontrado o no verificable.")
        path = _path_of(rec)
        try:
            if not path.is_file():
                raise BackupError("file_missing", "El archivo del respaldo no existe.")
            if rec.sha256 and _file_sha256(path) != rec.sha256:
                raise BackupError("checksum_mismatch", "La huella SHA-256 del archivo no coincide con el registro.")
            details = check_container(path, s)
        except BackupError as exc:
            rec.status, rec.error_code = "fallida", exc.code
            rec.verify_details = {"error": exc.code, "checked_at": utcnow().isoformat()}
            _save(db, rec, path)
            log.error("backup verification failed id=%s code=%s", rec.id, exc.code)
            audit.record("backup.verify", "failure", SYSTEM, resource_type="backup", resource_id=rec.id,
                         details={"error": exc.code})
            audit.security_event("backup.verify_failed", "high", details={"backup_id": rec.id, "error": exc.code})
            raise
        rec.status, rec.error_code, rec.verified_at, rec.verify_details = "verificada", None, utcnow(), details
        _save(db, rec, path)
        audit.record("backup.verify", "success", SYSTEM, resource_type="backup", resource_id=rec.id, details=details)
        return rec
    finally:
        db.close()


# ------------------------------------------------------------------------------------------ restore

RESTORE_PHRASE = "RESTAURAR {db}"


def app_running(port: int = 8000) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sk:
        sk.settimeout(0.5)
        return sk.connect_ex(("127.0.0.1", port)) == 0


def _safe_target(base: Path, name: str) -> Path:
    rel = name.removeprefix("storage/")
    parts = rel.split("/")
    if not name.startswith("storage/") or any(not _NAME_OK.match(p) or p in (".", "..") for p in parts):
        raise BackupError("manifest_invalid", "Ruta de archivo inválida en el respaldo.")
    p = (base / Path(*parts)).resolve()
    if not p.is_relative_to(base):
        raise BackupError("manifest_invalid", "Ruta de archivo inválida en el respaldo.")
    return p


def restore(path: Path, confirm: str, *, check_app: bool = True, safety_backup: bool = True) -> dict:
    """Replaces the active database and storage with the content of ``path``.

    Order: the backup is first verified in the scratch database (a broken file never touches the
    real data); then a safety backup of the current state is taken; then the database is replaced and
    the current storage folder is moved aside (kept, never deleted); finally pending migrations,
    system roles and the meeting retention policies are applied again and the register is synced."""
    s = _settings()
    target = s.active_database
    if confirm != RESTORE_PHRASE.format(db=target):
        raise BackupError("confirmation_required", f'Escriba exactamente "{RESTORE_PHRASE.format(db=target)}".')
    if check_app and app_running():
        raise BackupError("app_running", "Detenga la aplicación (puerto 8000) antes de restaurar.")
    path = path.resolve()
    if not path.is_file() or path.suffix != SUFFIX:
        raise BackupError("file_missing", "El archivo de respaldo no existe.")
    key = _key(s)
    t0 = time.monotonic()
    check_container(path, s)
    safety = None
    if safety_backup:
        safety = create("pre-restauracion", verify_after=False).id
    with _lock(s):
        migr = make_engine("migrator", target)
        try:
            with migr.begin() as c:
                c.execute(text("SET FOREIGN_KEY_CHECKS=0"))
                for (t,) in c.execute(text("SELECT table_name FROM information_schema.tables "
                                           "WHERE table_schema = :d AND table_type = 'BASE TABLE'"), {"d": target}):
                    c.execute(text(f"DROP TABLE `{t}`"))
                c.execute(text("SET FOREIGN_KEY_CHECKS=1"))
        finally:
            migr.dispose()
        base = s.storage_dir.resolve()
        moved = None
        if base.exists():
            moved = base.with_name(f"{base.name}.before-restore-{utcnow():%Y%m%dT%H%M%SZ}")
            os.replace(base, moved)
        base.mkdir(parents=True)
        files = 0
        with path.open("rb") as f:
            for e in container.entries(f, key):
                if e.name == DUMP_ENTRY:
                    with _client_cnf(s, s.mysql_migrator_user, s.mysql_migrator_password) as cnf:
                        _load_sql(s, cnf, target, e.blocks())
                elif e.name.startswith("storage/"):
                    dest = _safe_target(base, e.name)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with dest.open("xb") as out:
                        for b in e.blocks():
                            out.write(b)
                    files += 1
    _post_restore(target, s)
    db = get_sessionmaker()()
    try:
        synced = sync_register(db)
        from app.services import meetings
        retention = meetings.apply_retention(db)
    finally:
        db.close()
    result = {"file": path.name, "database": target, "files": files, "storage_moved_to": moved.name if moved else None,
              "safety_backup": safety, "register_synced": synced, "retention": retention,
              "seconds": round(time.monotonic() - t0, 1)}
    audit.record("backup.restore", "success", SYSTEM, resource_type="backup", details=result)
    audit.security_event("backup.restored", "medium", details={"file": path.name})
    return result


def _post_restore(target: str, s: Settings) -> None:
    args = [sys.executable, "-m", "alembic"]
    if target == s.mysql_test_database:
        args += ["-x", "db=test"]
    subprocess.run(args + ["upgrade", "head"], cwd=BACKEND_DIR, check=True, stdout=subprocess.DEVNULL,  # noqa: S603  # nosec B603
                   **_hidden_window())
    from app.services import organizations
    db = get_sessionmaker()()
    try:
        for org in db.scalars(select(Organization)):
            organizations.sync_system_roles(db, org)
        db.commit()
    finally:
        db.close()


# -------------------------------------------------------------------------------------------- prune

def prune(now=None) -> dict:
    """Deletes backup files past ``BACKUP_KEEP_DAYS``. Never touches the newest verified backup and
    keeps at least ``BACKUP_MIN_KEEP`` verified ones. Register rows stay, marked ``eliminada``."""
    s = _settings()
    now = now or utcnow()
    cutoff = now - timedelta(days=s.backup_keep_days)
    db = get_sessionmaker()()
    deleted = []
    try:
        with _lock(s):
            recs = list(db.scalars(select(BackupRecord).where(BackupRecord.database_name == s.active_database,
                                                              BackupRecord.status != "eliminada")
                                   .order_by(BackupRecord.created_at.desc())))
            verified = [r for r in recs if r.status == "verificada"]
            protected = {r.id for r in verified[:max(1, s.backup_min_keep)]}
            for r in recs:
                if r.id in protected or r.created_at >= cutoff or r.status == "en_curso":
                    continue
                path = _path_of(r)
                if path.exists():
                    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
                    path.unlink()
                r.status, r.deleted_at = "eliminada", now
                _write_sidecar(r, path)
                deleted.append(r.id)
            db.commit()
    finally:
        db.close()
    if deleted:
        audit.record("backup.prune", "success", SYSTEM, resource_type="backup",
                     details={"deleted": len(deleted), "ids": deleted[:50]})
    return {"deleted": len(deleted)}


def status_summary(db: Session) -> dict:
    """Metadata for the security center (no paths, no hashes)."""
    s = _settings()
    q = select(BackupRecord).where(BackupRecord.database_name == s.active_database)
    last = db.scalars(q.order_by(BackupRecord.created_at.desc()).limit(1)).first()
    last_ok = db.scalars(q.where(BackupRecord.status == "verificada")
                         .order_by(BackupRecord.verified_at.desc()).limit(1)).first()
    available = db.scalars(q.where(BackupRecord.status == "verificada")).all()
    return {
        "configured": s.backup_encryption_key is not None and bool(s.mysql_backup_user),
        "last_attempt_at": last.created_at if last else None,
        "last_status": last.status if last else None,
        "last_error": last.error_code if last else None,
        "last_verified_at": last_ok.verified_at if last_ok else None,
        "verified_available": len(available),
        "keep_days": s.backup_keep_days,
    }
