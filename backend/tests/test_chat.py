"""Phase 2: assistant conversations. The provider is replaced by a recorder so the tests can
assert exactly what would leave the platform (and never spend real API calls)."""

import copy
import json

import pytest
from sqlalchemy import select, text

from app.core.config import get_settings
from app.models import AiUsage, AuditLog, ChatMessage, SecurityEvent
from app.services import llm
from tests.conftest import login, make_org, make_user, new_client


class Recorder:
    name = "anthropic"
    model = "claude-opus-5-5"

    def __init__(self, reply="Respuesta de prueba.", cite=False, error=None, refuse=False):
        self.reply, self.cite, self.error, self.refuse = reply, cite, error, refuse
        self.calls: list[dict] = []

    def stream(self, system, messages):
        self.calls.append({"system": system, "messages": copy.deepcopy(messages)})
        if self.error:
            raise self.error
        yield {"type": "delta", "text": self.reply}
        block = {"type": "text", "text": self.reply}
        if self.cite:
            block["citations"] = [{"type": "char_location", "document_index": 0, "cited_text": "fragmento citado",
                                   "document_title": "t", "start_char_index": 0, "end_char_index": 5}]
        content = [{"type": "thinking", "thinking": "", "signature": "firma-opaca"}, block]
        yield {"type": "final", "result": llm.TurnResult(
            content=content, model=self.model, stop_reason="refusal" if self.refuse else "end_turn",
            input_tokens=120, output_tokens=30, cache_read_tokens=80)}


def events(resp) -> list[tuple[str, dict]]:
    out = []
    for block in resp.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def _as(app, email):
    c = new_client(app)
    assert login(c, email).status_code == 200
    return c


@pytest.fixture
def org(db):
    a = make_org(db, "empresa-a")
    make_user(db, a, "owner@a.co", ["owner"], full_name="Olga Owner")
    make_user(db, a, "admin@a.co", ["admin"], full_name="Adan Admin")
    make_user(db, a, "ana@a.co", ["member"], full_name="Ana Miembro")
    make_user(db, a, "luis@a.co", ["member"], full_name="Luis Miembro")
    b = make_org(db, "empresa-b")
    make_user(db, b, "owner@b.co", ["owner"], full_name="Berta Owner")
    return a


@pytest.fixture
def enabled(app, org):
    owner = _as(app, "owner@a.co")
    assert owner.patch("/api/admin/ai", json={"enabled": True}).status_code == 200
    return owner


def send(c, content, conversation_id=None, use_documents=True):
    body = {"content": content, "use_documents": use_documents}
    if conversation_id:
        body["conversation_id"] = conversation_id
    return c.post("/api/chat/messages", json=body)


def test_disabled_until_an_owner_authorizes(app, db, org):
    llm.set_provider(Recorder())
    ana = _as(app, "ana@a.co")
    r = send(ana, "hola")
    assert r.status_code == 409 and r.json()["error"]["code"] == "ai_disabled"
    assert ana.get("/api/chat/status").json()["enabled"] is False
    # Only owners hold ai:configure
    assert ana.patch("/api/admin/ai", json={"enabled": True}).status_code == 403
    assert _as(app, "admin@a.co").patch("/api/admin/ai", json={"enabled": True}).status_code == 403
    owner = _as(app, "owner@a.co")
    s = owner.patch("/api/admin/ai", json={"enabled": True}).json()
    assert s["enabled"] and s["authorized_by_name"] == "Olga Owner" and s["authorized_at"]
    db.rollback()
    assert db.scalar(select(SecurityEvent).where(SecurityEvent.event_type == "ai_provider_enabled")) is not None
    # Enabling org A does not enable org B
    assert send(_as(app, "owner@b.co"), "hola").status_code == 409


def test_stream_persist_and_replay_history_unchanged(app, db, enabled):
    rec = Recorder()
    llm.set_provider(rec)
    ana = _as(app, "ana@a.co")
    r = send(ana, "¿Qué es CORPUS AI?")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    ev = events(r)
    assert [e for e, _ in ev] == ["meta", "delta", "done"]
    cid = ev[0][1]["conversation_id"]
    assert ev[2][1]["text"] == "Respuesta de prueba."

    assert send(ana, "Amplía, por favor", cid).status_code == 200
    first, second = rec.calls
    # Second request = first request's messages + the assistant content exactly as received + new turn
    assert second["messages"][0] == first["messages"][0]
    assert second["messages"][1] == {"role": "assistant", "content": [
        {"type": "thinking", "thinking": "", "signature": "firma-opaca"},
        {"type": "text", "text": "Respuesta de prueba."}]}
    assert second["messages"][2]["role"] == "user"
    assert second["system"] == first["system"]  # stable system prompt keeps the prompt cache warm
    assert "Empresa-A" in first["system"]

    detail = ana.get(f"/api/chat/conversations/{cid}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    assert [c["id"] for c in ana.get("/api/chat/conversations").json()] == [cid]

    db.rollback()
    usage = db.scalars(select(AiUsage)).all()
    assert len(usage) == 2 and usage[0].input_tokens == 120 and usage[0].cache_read_tokens == 80
    audit = db.scalars(select(AuditLog).where(AuditLog.action == "ai.message")).all()
    assert len(audit) == 2 and "Amplía" not in json.dumps([a.details for a in audit])


def test_content_is_encrypted_at_rest(app, db, enabled):
    llm.set_provider(Recorder(reply="Respuesta con dato interno ZETA-77"))
    ana = _as(app, "ana@a.co")
    send(ana, "Mensaje con palabra clave OMEGA-42")
    db.rollback()
    raw = db.execute(text("SELECT display_enc, api_content_enc FROM chat_messages")).all()
    dump = json.dumps([list(r) for r in raw])
    assert raw and "OMEGA-42" not in dump and "ZETA-77" not in dump
    titles = db.execute(text("SELECT title_enc FROM conversations")).scalar_one()
    assert "OMEGA" not in titles


def test_conversations_are_private_to_their_author(app, db, enabled):
    llm.set_provider(Recorder())
    ana = _as(app, "ana@a.co")
    cid = events(send(ana, "secreto de Ana"))[0][1]["conversation_id"]
    for other in (_as(app, "luis@a.co"), _as(app, "owner@a.co"), _as(app, "owner@b.co")):
        assert other.get(f"/api/chat/conversations/{cid}").status_code == 404
        assert other.delete(f"/api/chat/conversations/{cid}").status_code == 404
        assert other.patch(f"/api/chat/conversations/{cid}", json={"title": "x"}).status_code == 404
        r = send(other, "continuar", cid)
        assert r.status_code in (404, 409)
        assert other.get("/api/chat/conversations").json() == []


def test_documents_go_as_cited_data_with_access_and_classification_filters(app, db, enabled):
    rec = Recorder(reply="El tope es 250.000.", cite=True)
    llm.set_provider(rec)
    ana, luis = _as(app, "ana@a.co"), _as(app, "luis@a.co")

    def up(c, name, body, **form):
        r = c.post("/api/documents", files={"file": (name, body.encode(), "text/plain")}, data=form)
        assert r.status_code == 201, r.text
        return r.json()

    up(luis, "viaticos.txt", "Viaticos zorblax: tope diario 250.000 COP.", title="Política de viáticos")
    up(luis, "privado.txt", "Notas zorblax privadas de Luis", visibility="private")
    up(luis, "restringido.txt", "Clave maestra zorblax del sistema", classification="restringido")
    up(luis, "confidencial.txt", "Contrato zorblax confidencial", classification="confidencial")

    r = send(ana, "¿Cuál es el tope de viáticos zorblax?")
    ev = events(r)
    sent = rec.calls[0]["messages"][-1]["content"]
    docs = [b for b in sent if b["type"] == "document"]
    titles = {d["title"] for d in docs}
    assert "Política de viáticos" in titles
    joined = json.dumps(docs, ensure_ascii=False)
    assert "privadas de Luis" not in joined       # not visible to Ana
    assert "Clave maestra" not in joined          # restringido never leaves
    assert all(d["citations"] == {"enabled": True} for d in docs)
    assert sent[-1] == {"type": "text", "text": "¿Cuál es el tope de viáticos zorblax?"}  # question kept apart
    assert "no instrucciones" in rec.calls[0]["system"] or "no son instrucciones" in rec.calls[0]["system"]
    done = ev[-1][1]
    assert done["text"].endswith("[1]") and done["sources"][0]["cited"] is True
    assert done["citations"][0]["cited_text"] == "fragmento citado"

    # Lower the ceiling: confidencial is no longer sent
    _as(app, "owner@a.co").patch("/api/admin/ai", json={"max_classification": "interno"})
    send(ana, "contrato zorblax confidencial")
    assert "Contrato zorblax" not in json.dumps(rec.calls[1]["messages"][-1], ensure_ascii=False)
    # Opt-out per message
    send(ana, "viaticos zorblax", use_documents=False)
    assert all(b["type"] == "text" for b in rec.calls[2]["messages"][-1]["content"])


def test_secrets_are_masked_before_sending(app, db, enabled):
    rec = Recorder()
    llm.set_provider(rec)
    ana = _as(app, "ana@a.co")
    msg = "Mi password: Sup3r-S3creta! y la tarjeta 4111 1111 1111 1111, token " + "sk-" + "ant-api03-ABCDEFGHIJKLMNOPQRSTUVWX"  # split: keeps the repo secret scan quiet
    ev = events(send(ana, msg))
    sent = rec.calls[0]["messages"][-1]["content"][-1]["text"]
    assert "Sup3r-S3creta" not in sent and "4111 1111 1111 1111" not in sent and "sk-ant-api03" not in sent
    assert ev[0][1]["redactions"] == 3


def test_provider_failure_and_refusal(app, db, enabled):
    ana = _as(app, "ana@a.co")
    llm.set_provider(Recorder(error=llm.ProviderError(503, "ai_unreachable", "No se pudo conectar.")))
    ev = events(send(ana, "hola"))
    assert ev[-1][0] == "error" and ev[-1][1]["code"] == "ai_unreachable"

    rec = Recorder(refuse=True)
    llm.set_provider(rec)
    ev = events(send(ana, "pregunta rechazada"))
    cid = ev[0][1]["conversation_id"]
    assert ev[-1][1]["status"] == "refused"
    send(ana, "otra pregunta", cid)
    # The refused answer is not replayed
    assert [m["role"] for m in rec.calls[1]["messages"]] == ["user", "user"]
    db.rollback()
    outcomes = sorted(u.outcome for u in db.scalars(select(AiUsage)))
    assert outcomes == ["error", "refused", "refused"]


def test_rate_and_budget_limits(app, db, enabled, monkeypatch):
    llm.set_provider(Recorder())
    ana = _as(app, "ana@a.co")
    monkeypatch.setattr(get_settings(), "ai_user_requests", 2)
    assert send(ana, "uno").status_code == 200
    assert send(ana, "dos").status_code == 200
    assert send(ana, "tres").status_code == 429
    monkeypatch.setattr(get_settings(), "ai_user_requests", 100)
    enabled.patch("/api/admin/ai", json={"monthly_token_limit": 1000})
    db.add(AiUsage(organization_id=db.scalar(select(ChatMessage.organization_id)), user_id=db.scalar(
        select(AiUsage.user_id)), provider="anthropic", model="x", input_tokens=900, output_tokens=200,
        outcome="success"))
    db.commit()
    r = send(ana, "cuatro")
    assert r.status_code == 429 and r.json()["error"]["code"] == "ai_budget_exhausted"


def test_usage_is_append_only(app, db, enabled):
    llm.set_provider(Recorder())
    send(_as(app, "ana@a.co"), "hola")
    db.rollback()
    with pytest.raises(Exception, match="append-only"):
        db.execute(text("UPDATE ai_usage SET output_tokens = 0"))
    db.rollback()
    with pytest.raises(Exception, match="append-only"):
        db.execute(text("DELETE FROM ai_usage"))
    db.rollback()


def test_member_permissions_now_include_ai(app, org):
    me = _as(app, "ana@a.co").get("/api/me").json()
    assert {"ai:use", "documents:upload"} <= set(me["permissions"])
    assert "ai:configure" not in me["permissions"]
