"""Phase 3: document intake, safe extraction, encrypted storage and access control."""

from pathlib import Path

from sqlalchemy import select

from app.core.config import get_settings
from app.models import AuditLog, Document, DocumentChunk
from tests.conftest import login, make_org, make_user, new_client
from tests.docfactory import make_docx, make_pdf


def _as(app, email):
    c = new_client(app)
    assert login(c, email).status_code == 200
    return c


def upload(c, name, data, **form):
    return c.post("/api/documents", files={"file": (name, data, "application/octet-stream")},
                  data={k: v for k, v in form.items() if v is not None})


def _setup(db):
    a = make_org(db, "empresa-a")
    from app.repositories import identity as repo
    from app.models import Department
    ventas = Department(organization_id=a.id, name="Ventas")
    legal = Department(organization_id=a.id, name="Legal")
    db.add_all([ventas, legal])
    db.commit()
    owner = make_user(db, a, "owner@a.co", ["owner"], full_name="Olga Owner")
    admin = make_user(db, a, "admin@a.co", ["admin"], full_name="Adan Admin")
    m1 = make_user(db, a, "ana@a.co", ["member"], full_name="Ana Ventas")
    m2 = make_user(db, a, "luis@a.co", ["member"], full_name="Luis Legal")
    m1.department_id, m2.department_id = ventas.id, legal.id
    db.commit()
    b = make_org(db, "empresa-b")
    make_user(db, b, "owner@b.co", ["owner"], full_name="Berta Owner")
    assert repo.get_department(db, a.id, ventas.id)
    return {"a": a, "ventas": ventas, "legal": legal, "owner": owner, "admin": admin, "m1": m1, "m2": m2}


def test_text_pdf_and_docx_are_extracted(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    r = upload(c, "notas.txt", "PolÃ­tica de viÃ¡ticos: tope diario 250.000 COP.".encode(), title="ViÃ¡ticos")
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "ready" and r.json()["chunk_count"] == 1 and r.json()["can_edit"]

    r = upload(c, "manual.pdf", make_pdf(["Primera pagina sobre vacaciones", "Segunda pagina sobre nomina"]))
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["file_type"] == "pdf" and doc["page_count"] == 2
    db.rollback()  # end the test session's snapshot so it sees the upload
    pages = db.scalars(select(DocumentChunk.page).where(DocumentChunk.document_id == doc["id"])).all()
    assert sorted(pages) == [1, 2]

    r = upload(c, "acta.docx", make_docx(["Acta del comitÃ©", "Se aprobÃ³ el presupuesto"]))
    assert r.status_code == 201, r.text
    assert r.json()["file_type"] == "docx"

    hits = c.get("/api/documents/search", params={"q": "nomina"}).json()
    assert hits and hits[0]["page"] == 2
    db.rollback()
    assert db.scalar(select(AuditLog).where(AuditLog.action == "documents.upload")) is not None


def test_real_type_is_checked_not_the_name(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    assert upload(c, "factura.pdf", b"MZ\x90\x00 this is a windows executable").json()["error"]["code"] == \
        "unsupported_type"
    assert upload(c, "notas.txt", make_pdf(["x"])).json()["error"]["code"] == "type_mismatch"
    assert upload(c, "script.sh", b"#!/bin/sh\nrm -rf /").json()["error"]["code"] == "unsupported_type"
    assert upload(c, "datos.txt", b"\xff\xfe\x00b\x00i\x00n").json()["error"]["code"] == "invalid_text"
    assert upload(c, "vacio.txt", b"").status_code == 400


def test_docx_bombs_and_entities_are_rejected(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    bomb = make_docx(["x"], extra={"word/media/huge.bin": b"\0" * (61 * 1024 * 1024)})
    assert len(bomb) < 1_000_000
    assert upload(c, "bomba.docx", bomb).json()["error"]["code"] == "unsafe_file"
    laughs = (b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]>'
              b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
              b'<w:body><w:p><w:r><w:t>&lol2;</w:t></w:r></w:p></w:body></w:document>')
    assert upload(c, "entidades.docx", make_docx([], document_xml=laughs)).json()["error"]["code"] == "unreadable_file"


def test_original_is_encrypted_untouched_and_name_sanitized(app, db):
    _setup(db)
    c = _as(app, "ana@a.co")
    data = "Contrato confidencial con clÃ¡usula de exclusividad.".encode()
    r = upload(c, "../../windows/system32/contrato.txt", data)
    assert r.status_code == 201
    db.rollback()
    doc = db.get(Document, r.json()["id"])
    assert doc.original_filename == "contrato.txt"
    stored = (Path(get_settings().storage_dir) / doc.organization_id / f"{doc.storage_key}.bin").read_bytes()
    assert b"exclusividad" not in stored and stored.startswith(b"CORPUS1")
    d = c.get(f"/api/documents/{doc.id}/download")
    assert d.status_code == 200 and d.content == data
    assert "attachment" in d.headers["content-disposition"]


def test_upload_size_limit(app, db, monkeypatch):
    _setup(db)
    c = _as(app, "ana@a.co")
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 2000)
    r = upload(c, "grande.txt", b"a" * 5000)
    assert r.status_code == 413


def test_visibility_rules(app, db):
    s = _setup(db)
    ana, luis = _as(app, "ana@a.co"), _as(app, "luis@a.co")
    org_doc = upload(ana, "general.txt", b"documento general visible").json()
    dept_doc = upload(ana, "ventas.txt", b"metas comerciales del trimestre", visibility="department",
                      department_id=s["ventas"].id).json()
    private = upload(ana, "privado.txt", b"borrador personal", visibility="private").json()

    luis_ids = {d["id"] for d in luis.get("/api/documents").json()}
    assert org_doc["id"] in luis_ids and dept_doc["id"] not in luis_ids and private["id"] not in luis_ids
    for doc in (dept_doc, private):
        assert luis.get(f"/api/documents/{doc['id']}").status_code == 404
        assert luis.get(f"/api/documents/{doc['id']}/download").status_code == 404
    assert luis.get("/api/documents/search", params={"q": "comerciales"}).json() == []
    # documents:manage sees everything in its organization
    admin_ids = {d["id"] for d in _as(app, "admin@a.co").get("/api/documents").json()}
    assert {org_doc["id"], dept_doc["id"], private["id"]} <= admin_ids
    # a department the user cannot pick from another organization
    assert upload(ana, "x.txt", b"x", visibility="department", department_id="no-existe").status_code == 400


def test_cross_org_and_ownership(app, db):
    _setup(db)
    ana = _as(app, "ana@a.co")
    doc = upload(ana, "a.txt", b"texto de la empresa a").json()
    other = _as(app, "owner@b.co")
    assert other.get(f"/api/documents/{doc['id']}").status_code == 404
    assert other.get(f"/api/documents/{doc['id']}/download").status_code == 404
    assert other.delete(f"/api/documents/{doc['id']}").status_code == 404
    assert other.get("/api/documents/search", params={"q": "empresa"}).json() == []

    luis = _as(app, "luis@a.co")
    assert luis.patch(f"/api/documents/{doc['id']}", json={"classification": "publico"}).status_code == 403
    assert luis.delete(f"/api/documents/{doc['id']}").status_code == 403
    assert ana.patch(f"/api/documents/{doc['id']}", json={"classification": "restringido"}).status_code == 200
    assert ana.delete(f"/api/documents/{doc['id']}").status_code == 200
    db.rollback()
    assert db.scalar(select(DocumentChunk).where(DocumentChunk.document_id == doc["id"])) is None
