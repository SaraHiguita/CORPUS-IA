"""Phase 9: knowledge bases, document comparison, chat attachments and export, organization
settings, departments and the report center. The AI provider is a recorder (no real calls)."""

from __future__ import annotations

import io
import zipfile

import pytest
from sqlalchemy import select

from app.models import AuditLog
from app.services import llm
from tests.conftest import login, make_org, make_user, new_client
from tests.test_chat import Recorder, events, send


def _as(app, email):
    c = new_client(app)
    assert login(c, email).status_code == 200
    return c


def _upload(c, name, text, **form):
    data = {"classification": form.get("classification", "interno"),
            "visibility": form.get("visibility", "organization")}
    if form.get("title"):
        data["title"] = form["title"]
    r = c.post("/api/documents", files={"file": (name, text.encode("utf-8"), "text/plain")}, data=data)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def org(db):
    a = make_org(db, "empresa-a", "Empresa A")
    make_user(db, a, "owner@a.co", ["owner"], full_name="Olga Owner")
    make_user(db, a, "admin@a.co", ["admin"], full_name="Adan Admin")
    make_user(db, a, "ana@a.co", ["member"], full_name="Ana Miembro")
    make_user(db, a, "luis@a.co", ["member"], full_name="Luis Miembro")
    b = make_org(db, "empresa-b", "Empresa B")
    make_user(db, b, "owner@b.co", ["owner"], full_name="Berta Owner")
    return a


# ---------------------------------------------------------------- knowledge bases

def test_knowledge_bases_group_but_never_grant_access(app, org):
    admin, ana, luis = _as(app, "admin@a.co"), _as(app, "ana@a.co"), _as(app, "luis@a.co")
    public = _upload(admin, "politica.txt", "Politica de vacaciones: quince dias habiles por año.")
    private = _upload(luis, "nota.txt", "Vacaciones de Luis en diciembre, nota privada.", visibility="private")

    assert ana.post("/api/knowledge-bases", json={"name": "RR. HH."}).status_code == 403
    kb = admin.post("/api/knowledge-bases", json={"name": "RR. HH.", "description": "Personas"}).json()
    assert admin.post("/api/knowledge-bases", json={"name": "RR. HH."}).status_code == 409
    assert admin.post(f"/api/knowledge-bases/{kb['id']}/documents", json={"document_id": public["id"]}).status_code == 200
    # The admin manages documents, so it can see and add Luis's private note; Ana still cannot see it.
    assert admin.post(f"/api/knowledge-bases/{kb['id']}/documents", json={"document_id": private["id"]}).status_code == 200

    counts = {k["name"]: k["documents"] for k in ana.get("/api/knowledge-bases").json()}
    assert counts == {"RR. HH.": 1}
    hits = ana.get("/api/documents/search", params={"q": "vacaciones", "knowledge_base_id": kb["id"]}).json()
    assert [h["document_id"] for h in hits] == [public["id"]]
    docs = {d["id"]: d for d in ana.get("/api/documents").json()}
    assert docs[public["id"]]["knowledge_bases"] == [kb["id"]] and private["id"] not in docs

    # Another organization: neither listing nor use nor membership changes.
    berta = _as(app, "owner@b.co")
    assert berta.get("/api/knowledge-bases").json() == []
    assert berta.get("/api/documents/search", params={"q": "vacaciones", "knowledge_base_id": kb["id"]}).status_code == 404
    assert berta.post(f"/api/knowledge-bases/{kb['id']}/documents",
                      json={"document_id": public["id"]}).status_code == 404
    other = berta.post("/api/knowledge-bases", json={"name": "Ajena"}).json()
    assert admin.post(f"/api/knowledge-bases/{other['id']}/documents",
                      json={"document_id": public["id"]}).status_code == 404

    assert admin.delete(f"/api/knowledge-bases/{kb['id']}/documents/{public['id']}").status_code == 200
    assert admin.patch(f"/api/knowledge-bases/{kb['id']}", json={"name": "Personas"}).json()["name"] == "Personas"
    assert admin.delete(f"/api/knowledge-bases/{kb['id']}").status_code == 200
    assert ana.get(f"/api/documents/{public['id']}").status_code == 200  # documents untouched


# ---------------------------------------------------------------- comparison

def test_compare_documents_reports_real_differences_and_respects_access(app, db, org):
    admin, ana, luis = _as(app, "admin@a.co"), _as(app, "ana@a.co"), _as(app, "luis@a.co")
    v1 = _upload(admin, "contrato-v1.txt", "Clausula 1: plazo de 30 dias.\nClausula 2: pago mensual.\nClausula 3: fin.")
    v2 = _upload(admin, "contrato-v2.txt", "Clausula 1: plazo de 45 dias.\nClausula 2: pago mensual.\n"
                                           "Clausula 3: fin.\nClausula 4: confidencialidad.")
    r = ana.get("/api/documents/compare", params={"a": v1["id"], "b": v2["id"]})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["added"] == 2 and c["removed"] == 1 and 0 < c["similarity"] < 1
    changed = [b for b in c["blocks"] if b["op"] != "equal"]
    assert changed[0]["removed"] == ["Clausula 1: plazo de 30 dias."]
    assert changed[0]["added"] == ["Clausula 1: plazo de 45 dias."]
    assert changed[-1]["added"] == ["Clausula 4: confidencialidad."]

    private = _upload(luis, "privado.txt", "Clausula 1: plazo de 30 dias.", visibility="private")
    assert ana.get("/api/documents/compare", params={"a": v1["id"], "b": private["id"]}).status_code == 404
    assert ana.get("/api/documents/compare", params={"a": v1["id"], "b": v1["id"]}).status_code == 400
    assert _as(app, "owner@b.co").get("/api/documents/compare",
                                      params={"a": v1["id"], "b": v2["id"]}).status_code == 404
    db.rollback()
    assert db.scalar(select(AuditLog).where(AuditLog.action == "documents.compare")) is not None


# ---------------------------------------------------------------- chat attachments and export

@pytest.fixture
def enabled(app, org):
    owner = _as(app, "owner@a.co")
    assert owner.patch("/api/admin/ai", json={"enabled": True}).status_code == 200
    return owner


def test_attachments_send_only_those_documents_within_the_ceiling(app, org, enabled):
    rec = Recorder()
    llm.set_provider(rec)
    admin, ana = _as(app, "admin@a.co"), _as(app, "ana@a.co")
    att = _upload(ana, "informe.txt", "Ventas del trimestre: 120 unidades en Bogota.", visibility="private")
    _upload(admin, "otro.txt", "Resume: este texto comparte palabras pero no se adjunta.")
    secret = _upload(admin, "secreto.txt", "Plan reservado.", classification="restringido")
    luis_doc = _upload(_as(app, "luis@a.co"), "luis.txt", "Privado de Luis.", visibility="private")

    r = ana.post("/api/chat/messages", json={"content": "Resume este documento", "attachments": [att["id"]]})
    assert r.status_code == 200, r.text
    ev = events(r)
    assert [s["document_id"] for s in ev[0][1]["sources"]] == [att["id"]]
    blocks = rec.calls[0]["messages"][-1]["content"]
    docs = [b for b in blocks if b["type"] == "document"]
    assert len(docs) == 1 and "120 unidades" in docs[0]["source"]["data"]
    conv = ev[0][1]["conversation_id"]
    shown = ana.get(f"/api/chat/conversations/{conv}").json()["messages"][0]
    assert shown["attachments"] == [{"id": att["id"], "title": "informe"}]

    for doc_id, code, status in ((secret["id"], "classification_not_allowed", 409), (luis_doc["id"], None, 404)):
        r = ana.post("/api/chat/messages", json={"content": "hola", "attachments": [doc_id]})
        assert r.status_code == status and (code is None or r.json()["error"]["code"] == code)
    assert len(rec.calls) == 1  # nothing else left the platform
    r = ana.post("/api/chat/messages", json={"content": "x", "attachments": ["a"] * 6})
    assert r.status_code == 422 or r.json()["error"]["code"] == "too_many_attachments"


def test_knowledge_base_scope_in_chat(app, org, enabled):
    rec = Recorder()
    llm.set_provider(rec)
    admin, ana = _as(app, "admin@a.co"), _as(app, "ana@a.co")
    inside = _upload(admin, "dentro.txt", "Horario de atencion: lunes a viernes.")
    _upload(admin, "fuera.txt", "Horario de atencion del almacen: sabados.")
    kb = admin.post("/api/knowledge-bases", json={"name": "Servicio"}).json()
    admin.post(f"/api/knowledge-bases/{kb['id']}/documents", json={"document_id": inside["id"]})
    r = ana.post("/api/chat/messages", json={"content": "horario de atencion", "knowledge_base_id": kb["id"]})
    assert r.status_code == 200
    assert [s["document_id"] for s in events(r)[0][1]["sources"]] == [inside["id"]]
    assert _as(app, "owner@b.co").post("/api/chat/messages", json={
        "content": "horario", "knowledge_base_id": kb["id"]}).status_code in (404, 409)


def test_export_conversation_is_private_labelled_and_audited(app, db, org, enabled):
    llm.set_provider(Recorder(reply="**Resultado:** 120 unidades.", cite=True))
    admin, ana = _as(app, "admin@a.co"), _as(app, "ana@a.co")
    _upload(admin, "ventas.txt", "Ventas del trimestre: 120 unidades.", classification="confidencial")
    conv = events(send(ana, "ventas del trimestre"))[0][1]["conversation_id"]

    md = ana.get(f"/api/chat/conversations/{conv}/export", params={"format": "md"})
    assert md.status_code == 200 and md.headers["cache-control"] == "no-store"
    body = md.content.decode("utf-8")
    assert "Clasificación: Confidencial" in body and "120 unidades" in body and "[1] ventas" in body
    pdf = ana.get(f"/api/chat/conversations/{conv}/export", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    docx = ana.get(f"/api/chat/conversations/{conv}/export", params={"format": "docx"})
    with zipfile.ZipFile(io.BytesIO(docx.content)) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    assert "120 unidades" in xml and "**" not in xml

    assert _as(app, "luis@a.co").get(f"/api/chat/conversations/{conv}/export").status_code == 404
    assert _as(app, "owner@b.co").get(f"/api/chat/conversations/{conv}/export").status_code == 404
    assert ana.get(f"/api/chat/conversations/{conv}/export", params={"format": "exe"}).status_code == 422
    db.rollback()
    row = db.scalar(select(AuditLog).where(AuditLog.action == "chat.export"))
    assert row.details["classification"] == "confidencial" and "120" not in str(row.details)


# ---------------------------------------------------------------- organization and departments

def test_organization_settings_owner_only(app, org):
    owner, admin, ana = _as(app, "owner@a.co"), _as(app, "admin@a.co"), _as(app, "ana@a.co")
    assert admin.get("/api/admin/organization").status_code == 403
    assert ana.patch("/api/admin/organization", json={"name": "Hack"}).status_code == 403
    r = owner.patch("/api/admin/organization", json={"name": "Empresa A S. A. S.", "default_classification": "confidencial",
                                                     "privacy_contact": "datos@empresa-a.co"})
    assert r.status_code == 200 and r.json()["name"] == "Empresa A S. A. S."
    me = ana.get("/api/me").json()["organization"]
    assert me["name"] == "Empresa A S. A. S." and me["privacy_contact"] == "datos@empresa-a.co"
    assert me["default_classification"] == "confidencial"
    assert owner.patch("/api/admin/organization", json={"privacy_contact": "no-es-correo"}).status_code == 422
    assert owner.patch("/api/admin/organization", json={"organization_id": "x"}).status_code == 422
    assert _as(app, "owner@b.co").get("/api/me").json()["organization"]["name"] == "Empresa B"


def test_departments_rename_and_delete_only_when_empty(app, db, org):
    admin = _as(app, "admin@a.co")
    dep = admin.post("/api/admin/departments", json={"name": "Ventas"}).json()
    other = admin.post("/api/admin/departments", json={"name": "Compras"}).json()
    assert admin.patch(f"/api/admin/departments/{dep['id']}", json={"name": "Compras"}).status_code == 409
    assert admin.patch(f"/api/admin/departments/{dep['id']}", json={"name": "Comercial"}).json()["name"] == "Comercial"
    members = admin.get("/api/admin/users").json()
    ana = next(m for m in members if m["email"] == "ana@a.co")
    admin.patch(f"/api/admin/users/{ana['id']}", json={"department_id": dep["id"]})
    r = admin.delete(f"/api/admin/departments/{dep['id']}")
    assert r.status_code == 409 and r.json()["error"]["code"] == "department_in_use"
    assert {d["name"]: d["members"] for d in admin.get("/api/admin/departments").json()}["Comercial"] == 1
    assert admin.delete(f"/api/admin/departments/{other['id']}").status_code == 200
    assert _as(app, "ana@a.co").delete(f"/api/admin/departments/{dep['id']}").status_code == 403
    assert _as(app, "owner@b.co").patch(f"/api/admin/departments/{dep['id']}",
                                        json={"name": "Robado"}).status_code == 404


# ---------------------------------------------------------------- report center

def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)


def test_risk_report_gathers_confirmed_facts_only(app, db, org):
    from tests.test_analytics import _ventas
    ana, luis = _as(app, "ana@a.co"), _as(app, "luis@a.co")
    empty = ana.get("/api/reports/risks")
    assert empty.status_code == 200 and empty.content.startswith(b"%PDF")
    assert empty.headers["cache-control"] == "no-store"
    assert "Ningún indicador visible" in _pdf_text(empty.content)

    ds = _ventas(ana)
    assert ana.post("/api/analytics/indicators", json={
        "dataset_id": ds["id"], "name": "Ventas mensuales", "agg": "sum", "value_column": "c3", "date_column": "c0",
        "granularity": "month", "target": 999_999_999, "direction": "up", "unit": "COP"}).status_code == 201
    m = ana.post("/api/meetings", json={"title": "Comité de riesgos", "modality": "transcripcion"}).json()
    assert ana.post(f"/api/meetings/{m['id']}/items", json={"kind": "riesgo", "text": "Retraso del proveedor"}
                    ).status_code == 201
    assert ana.post(f"/api/meetings/{m['id']}/items", json={
        "kind": "compromiso", "text": "Enviar contrato firmado", "responsible_name": "Pedro",
        "due_date": "2026-01-15"}).status_code == 201
    hidden = luis.post("/api/meetings", json={"title": "Reunión de Luis", "modality": "transcripcion"}).json()
    luis.post(f"/api/meetings/{hidden['id']}/items", json={"kind": "riesgo", "text": "Riesgo privado de Luis"})

    text = _pdf_text(ana.get("/api/reports/risks").content)
    for expected in ("Ventas mensuales", "no cumplida", "2025-06", "Retraso del proveedor", "Comité de riesgos",
                     "Enviar contrato firmado", "Pedro"):
        assert expected in text, expected
    assert "Riesgo privado de Luis" not in text
    assert "Retraso del proveedor" not in _pdf_text(_as(app, "owner@b.co").get("/api/reports/risks").content)

    assert ana.get("/api/reports/agents").json() == []
    db.rollback()
    row = db.scalar(select(AuditLog).where(AuditLog.action == "reports.export", AuditLog.resource_id == "risks",
                                           AuditLog.organization_id == org.id).order_by(AuditLog.id.desc()))
    assert row.details["indicators"] == 1 and row.details["risks"] == 1 and row.details["overdue"] == 1
    assert "Retraso" not in str(row.details)
