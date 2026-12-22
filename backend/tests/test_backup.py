"""Phase 8: encrypted backups. A backup only counts once it has really been restored and checked."""

from __future__ import annotations

import io
import os
import stat
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import utcnow
from app.models import AuditLog, BackupRecord, Document, SecurityEvent
from app.ops import backup, container
from tests.conftest import login, make_org, make_user, new_client
from tests.docfactory import make_docx

KEY = os.urandom(32)

needs_backup = pytest.mark.skipif(
    get_settings().backup_encryption_key is None or not get_settings().mysql_backup_user
    or not (get_settings().mysql_bin_dir / "mysqldump.exe").is_file(),
    reason="backup accounts/key or MySQL client tools not configured (scripts/setup-backup.ps1)")


def _pack(entries: dict[str, bytes], key: bytes = KEY) -> bytes:
    buf = io.BytesIO()
    arc = container.ArchiveWriter(buf, key)
    for name, data in entries.items():
        arc.add(name, iter([data]))
    arc.close()
    return buf.getvalue()


def _unpack(blob: bytes, key: bytes = KEY) -> dict[str, bytes]:
    return {e.name: e.read_all(10_000_000) for e in container.entries(io.BytesIO(blob), key)}


# ----------------------------------------------------------------------------- container (no database)

def test_container_roundtrip_multi_chunk_and_no_plaintext():
    big = os.urandom(container.CHUNK * 2 + 123)          # spans several encrypted chunks
    secret = b"CONFIDENCIAL: nomina 2026 " * 1000
    blob = _pack({"database.sql": secret, "storage/x/a.bin": big, "empty": b""})
    assert b"CONFIDENCIAL" not in blob and b"database.sql" not in blob   # names are encrypted too
    out = _unpack(blob)
    assert out == {"database.sql": secret, "storage/x/a.bin": big, "empty": b""}


@pytest.mark.parametrize("mutate", [
    lambda b: b[:-1],                                   # truncated
    lambda b: b[:len(b) // 2],                          # cut in the middle (no final chunk)
    lambda b: b + b"\x00",                              # trailing garbage after the final chunk
    lambda b: b[:200] + bytes([b[200] ^ 1]) + b[201:],  # one flipped bit
    lambda b: b"XXXXXXXX" + b[8:],                      # not a backup
])
def test_container_rejects_tampering(mutate):
    blob = _pack({"database.sql": os.urandom(container.CHUNK + 50)})
    with pytest.raises(container.ContainerError):
        _unpack(mutate(blob))


def test_container_rejects_chunk_reordering_and_wrong_key():
    blob = _pack({"database.sql": os.urandom(container.CHUNK * 3)})
    with pytest.raises(container.ContainerError):
        _unpack(blob, os.urandom(32))
    # swap the first two chunks (each: 4-byte length + ciphertext)
    head, rest = blob[:28], blob[28:]
    n1 = int.from_bytes(rest[:4], "big") + 4
    n2 = int.from_bytes(rest[n1:n1 + 4], "big") + 4
    swapped = head + rest[n1:n1 + n2] + rest[:n1] + rest[n1 + n2:]
    with pytest.raises(container.ContainerError):
        _unpack(swapped)


def test_container_reports_digest_mismatch_inside_the_stream():
    buf = io.BytesIO()
    w = container.EncryptedWriter(buf, KEY)
    w.write(b"F\x00\x04test" + b"D" + len(__import__("zlib").compress(b"abc")).to_bytes(4, "big")
            + __import__("zlib").compress(b"abc") + b"E" + b"\x00" * 32 + b"Z")
    w.close()
    with pytest.raises(container.ContainerError, match="digest"):
        _unpack(buf.getvalue())


# ----------------------------------------------------------------------- real backup / verify / restore

def _setup_with_document(app, db):
    a = make_org(db, "empresa-a")
    make_user(db, a, "owner@a.co", ["owner"])
    c = new_client(app)
    assert login(c, "owner@a.co").status_code == 200
    r = c.post("/api/documents", files={"file": ("plan.docx", make_docx(["Plan estrategico 2027"]), "application/octet-stream")})
    assert r.status_code == 201, r.text
    return a, c, r.json()["id"]


@needs_backup
def test_backup_is_verified_by_a_real_restore_and_restore_brings_data_back(app, db):
    a, c, doc_id = _setup_with_document(app, db)
    rec = backup.create("manual", verify_after=True)
    assert rec.status == "verificada" and rec.verified_at is not None
    d = rec.verify_details
    assert d["files_decrypted"] == 1 and d["audit_chain"] == "integra" and d["rows"] > 0
    path = backup._path_of(rec)
    assert path.is_file() and not os.access(path, os.W_OK)           # read-only on disk
    assert path.with_suffix(".json").is_file()
    assert b"Plan estrategico" not in path.read_bytes()

    # The scratch database is left empty.
    from sqlalchemy import text

    from app.db.session import make_engine
    eng = make_engine("restore", get_settings().mysql_restore_database)
    with eng.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE()")).scalar() == 0
    eng.dispose()

    # Lose data after the backup, then restore.
    assert c.delete(f"/api/documents/{doc_id}").status_code == 200
    db.rollback()
    assert db.get(Document, doc_id) is None
    with pytest.raises(backup.BackupError) as exc:
        backup.restore(path, "RESTAURAR otra_base", check_app=False)
    assert exc.value.code == "confirmation_required"
    db.close()
    res = backup.restore(path, f"RESTAURAR {get_settings().active_database}", check_app=False, safety_backup=True)
    assert res["files"] == 1 and res["safety_backup"] and res["storage_moved_to"]

    db.rollback()
    doc = db.get(Document, doc_id)
    assert doc is not None
    from app.services import documents
    assert documents.read_original(doc)[:2] == b"PK"                  # the encrypted original is back
    # The register knows about the backup (from the sidecars) and the restore is audited.
    assert db.get(BackupRecord, rec.id).status == "verificada"
    assert db.get(BackupRecord, res["safety_backup"]) is not None
    assert db.scalar(select(AuditLog).where(AuditLog.action == "backup.restore")) is not None
    from app.services import audit
    assert audit.verify_audit_chain(db)[0]


@needs_backup
def test_tampered_backup_fails_verification_and_raises_an_event(app, db):
    _setup_with_document(app, db)
    rec = backup.create("manual", verify_after=False)
    assert rec.status == "creada"
    path = backup._path_of(rec)
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    raw = bytearray(path.read_bytes())
    raw[len(raw) // 2] ^= 0x01
    path.write_bytes(bytes(raw))
    with pytest.raises(backup.BackupError) as exc:
        backup.verify(rec.id)
    assert exc.value.code == "checksum_mismatch"
    db.rollback()
    assert db.get(BackupRecord, rec.id).status == "fallida"
    assert db.scalar(select(SecurityEvent).where(SecurityEvent.event_type == "backup.verify_failed")) is not None
    # Even with a matching register hash, the container itself rejects the change.
    with pytest.raises(backup.BackupError) as exc2:
        backup.check_container(path)
    assert exc2.value.code == "container_invalid"


@needs_backup
def test_prune_keeps_newest_verified_and_marks_rows(db):
    make_org(db, "empresa-a")
    old = backup.create("manual", verify_after=True)
    newer = backup.create("programada", verify_after=True)
    with pytest.raises(Exception):  # noqa: B017 - the register is append-only (trigger)
        db.delete(db.get(BackupRecord, old.id))
        db.commit()
    db.rollback()
    res = backup.prune(now=utcnow() + timedelta(days=get_settings().backup_keep_days + 1))
    db.rollback()
    states = {r.id: r.status for r in db.scalars(select(BackupRecord))}
    min_keep = get_settings().backup_min_keep
    if min_keep >= 2:
        assert res["deleted"] == 0 and states[old.id] == "verificada"
    assert states[newer.id] == "verificada" and backup._path_of(newer).is_file()


def test_restore_refuses_without_phrase_or_with_app_running(monkeypatch, tmp_path: Path):
    f = tmp_path / "x.cbk"
    f.write_bytes(b"")
    with pytest.raises(backup.BackupError) as e1:
        backup.restore(f, "si")
    assert e1.value.code == "confirmation_required"
    monkeypatch.setattr(backup, "app_running", lambda port=8000: True)
    with pytest.raises(backup.BackupError) as e2:
        backup.restore(f, f"RESTAURAR {get_settings().active_database}")
    assert e2.value.code == "app_running"
