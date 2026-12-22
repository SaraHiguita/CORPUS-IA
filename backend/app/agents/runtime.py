"""Agent runtime: runs one execution in a worker thread.

Each model turn the provider may *propose* tool calls. For every proposal the runtime:
1. checks the tool is in the execution's tool list (frozen at launch, already narrowed to the
   catalog ceiling and the organization's configuration) — otherwise it is denied and logged
   as a security event; repeated attempts block the execution;
2. reloads the user's membership and permissions from the database (a revoked user or
   permission stops the agent immediately);
3. validates the arguments against the tool's closed schema;
4. for ``write`` tools, stops and waits for the user's explicit approval;
5. runs the tool through the regular services (same access filters and audit as the web app),
   masks secrets in the result and hands it back to the model as data.

Limits per execution: model turns, tool calls, tokens (delegations included), wall-clock time,
the organization's monthly token budget, and cancellation by the user.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.agents.catalog import AGENTS, SUPERVISOR, SYSTEM_PROMPT
from app.agents.tools import TOOLS, ToolEnv, ToolError, ToolResult, schema_for
from app.core.config import get_settings
from app.core.crypto import decrypt_field, encrypt_field
from app.core.redaction import redact
from app.core.security import utcnow
from app.db.session import get_sessionmaker
from app.models import Agent, AgentApproval, AgentExecution, AgentStep, AiUsage, Organization, User
from app.repositories import identity as repo
from app.services import audit, chat, llm
from app.services.audit import Actor
from app.services.organizations import ActorCtx

log = logging.getLogger("corpus.agents")

MAX_RESULT_CHARS = 30_000
MAX_DENIED = 3        # calls to tools outside the allowed list before the execution is blocked
MAX_INVALID = 5       # calls with invalid arguments before the execution stops
AUDIT_TOOL = "agents.tool"

ERROR_TEXT = {
    "ai_disabled": "La organización no ha autorizado el uso del proveedor de IA.",
    "ai_budget_exhausted": "La organización alcanzó su límite mensual de uso de IA.",
    "user_inactive": "El usuario ya no tiene acceso activo a la organización.",
    "agent_disabled": "El agente fue desactivado.",
    "refused": "El modelo no puede ayudar con esta solicitud.",
    "max_steps": "El agente alcanzó el máximo de pasos permitidos.",
    "max_tool_calls": "El agente alcanzó el máximo de llamadas a herramientas.",
    "max_tokens": "El agente alcanzó el límite de consumo de esta ejecución.",
    "timeout": "El agente superó el tiempo máximo de ejecución.",
    "blocked": "El agente intentó usar herramientas no permitidas y se detuvo por seguridad.",
    "invalid_calls": "El agente hizo demasiadas llamadas con argumentos no válidos.",
    "interrupted": "El servidor se reinició mientras el agente trabajaba.",
    "approval_expired": "La aprobación pendiente venció.",
    "internal_error": "Ocurrió un error interno en la ejecución.",
}


class Stop(Exception):
    """Ends an execution with a final status and an error code."""

    def __init__(self, status: str, code: str, message: str | None = None):
        self.status, self.code = status, code
        self.message = message or ERROR_TEXT.get(code, "La ejecución se detuvo.")


class Paused(Exception):
    """Raised when a write operation waits for human approval."""


# ---------------------------------------------------------------- encryption helpers

def aad(ex: AgentExecution, purpose: str) -> str:
    return f"agent:{ex.organization_id}:{ex.id}:{purpose}"


def enc(ex: AgentExecution, purpose: str, value: Any) -> str:
    return encrypt_field(json.dumps(value, ensure_ascii=False, default=str), aad(ex, purpose))


def dec(ex: AgentExecution, purpose: str, stored: str | None) -> Any:
    return None if stored is None else json.loads(decrypt_field(stored, aad(ex, purpose)))


def add_step(db: Session, ex: AgentExecution, kind: str, status: str, detail: dict, *, tool: str | None = None,
             duration_ms: int | None = None) -> AgentStep:
    seq = (db.scalar(select(AgentStep.seq).where(AgentStep.execution_id == ex.id)
                     .order_by(AgentStep.seq.desc()).limit(1)) or 0) + 1
    step = AgentStep(organization_id=ex.organization_id, execution_id=ex.id, seq=seq, kind=kind, tool=tool,
                     status=status, duration_ms=duration_ms, detail_enc=enc(ex, "step", detail))
    db.add(step)
    db.flush()
    return step


# ---------------------------------------------------------------- executor

_executor: ThreadPoolExecutor | None = None
_inline = False
_lock = threading.Lock()


def set_inline(inline: bool) -> None:
    """Tests run executions synchronously inside the request."""
    global _inline
    _inline = inline


def submit(execution_id: str) -> None:
    global _executor
    if _inline:
        run(execution_id)
        return
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=get_settings().agent_workers, thread_name_prefix="agent")
    _executor.submit(run, execution_id)


def recover_interrupted() -> int:
    """At startup: executions that were running when the server stopped cannot resume mid-turn."""
    db = get_sessionmaker()()
    try:
        res = db.execute(update(AgentExecution).where(AgentExecution.status.in_(("queued", "running")))
                         .values(status="interrupted", error_code="interrupted", finished_at=utcnow()))
        db.commit()
        return res.rowcount or 0
    finally:
        db.close()


# ---------------------------------------------------------------- context

def fresh_ctx(db: Session, org_id: str, user_id: str) -> tuple[ActorCtx, str | None, User]:
    """Reloads who the user is right now: suspensions and permission changes apply mid-run.
    The commit ends the current transaction: under REPEATABLE READ a running transaction would
    keep seeing the membership as it was when the transaction started."""
    db.commit()
    user = db.get(User, user_id)
    org = db.get(Organization, org_id)
    m = repo.get_membership_for_user(db, org_id, user_id)
    if user is None or not user.is_active or org is None or org.status != "active" or m is None \
            or m.status != "active":
        raise Stop("failed", "user_inactive")
    db.refresh(m)
    perms = frozenset(repo.permission_keys(m))
    if "agents:use" not in perms:
        raise Stop("failed", "user_inactive", "El usuario ya no tiene permiso para usar agentes.")
    ctx = ActorCtx(user_id=user_id, org_id=org_id, membership_id=m.id, permissions=perms,
                   role_keys=frozenset(r.key for r in m.roles), ip=None)
    return ctx, m.department_id, user


@dataclass
class Budget:
    deadline: float
    tokens_limit: int
    tokens_used: int = 0
    denied: int = 0
    invalid: int = 0


def agent_actor(ex: AgentExecution) -> Actor:
    return Actor(user_id=ex.user_id, org_id=ex.organization_id, ip=None, actor_type="agent")


# ---------------------------------------------------------------- main entry

def run(execution_id: str) -> None:
    db = get_sessionmaker()()
    try:
        claimed = db.execute(update(AgentExecution)
                             .where(AgentExecution.id == execution_id, AgentExecution.status == "queued")
                             .values(status="running")).rowcount
        db.commit()
        if not claimed:
            return
        ex = db.get(AgentExecution, execution_id)
        if ex.started_at is None:
            ex.started_at = utcnow()
        budget = Budget(deadline=time.monotonic() + get_settings().agent_run_seconds,
                        tokens_limit=ex.limits["max_tokens"], tokens_used=ex.input_tokens + ex.output_tokens)
        try:
            text = _loop(db, ex, budget, root=ex)
            _finish(db, ex, "completed", None, text)
        except Paused:
            db.commit()
        except Stop as stop:
            _finish(db, ex, stop.status, stop.code, None, stop.message)
    except Exception:
        log.exception("agent execution failed id=%s", execution_id)
        db.rollback()
        ex = db.get(AgentExecution, execution_id)
        if ex is not None and ex.status in ("queued", "running"):
            _finish(db, ex, "failed", "internal_error", None, ERROR_TEXT["internal_error"])
    finally:
        db.close()


def _finish(db: Session, ex: AgentExecution, status: str, code: str | None, text: str | None,
            message: str | None = None) -> None:
    ex.status, ex.error_code, ex.finished_at = status, code, utcnow()
    ex.pending_enc = None
    if text is not None:
        ex.result_enc = enc(ex, "result", {"text": text})
        add_step(db, ex, "final", "ok", {"text": text})
    else:
        add_step(db, ex, "error", "error", {"text": message or ERROR_TEXT.get(code or "", "")})
    db.commit()
    audit.record("agents.execution", "success" if status == "completed" else "failure", agent_actor(ex),
                 resource_type="agent_execution", resource_id=ex.id,
                 details={"agent": ex.agent_slug, "status": status, "error": code, "turns": ex.model_turns,
                          "tool_calls": ex.tool_calls, "parent": ex.parent_id,
                          "usage_in": ex.input_tokens, "usage_out": ex.output_tokens})


def _check_running(db: Session, ex: AgentExecution, root: AgentExecution, budget: Budget) -> None:
    db.commit()  # fresh snapshot: see a cancellation or a configuration change made meanwhile
    db.refresh(root, attribute_names=["cancel_requested"])
    if root.cancel_requested:
        raise Stop("cancelled", "cancelled", "Ejecución cancelada por el usuario.")
    if time.monotonic() > budget.deadline:
        raise Stop("limit_reached", "timeout")
    cfg = db.scalar(select(Agent).where(Agent.organization_id == ex.organization_id, Agent.slug == ex.agent_slug))
    if cfg is not None and not cfg.enabled:
        raise Stop("failed", "agent_disabled")


@dataclass
class _Run:
    db: Session
    ex: AgentExecution
    root: AgentExecution
    budget: Budget
    provider: llm.Provider
    policy: Any
    env: ToolEnv
    system: str
    specs: list[llm.ToolSpec]
    transcript: list[dict]


def _prepare(db: Session, ex: AgentExecution, budget: Budget, root: AgentExecution) -> _Run:
    policy = chat.ai_settings(db, ex.organization_id)
    if not policy.enabled:
        raise Stop("failed", "ai_disabled")
    ctx, department_id, _ = fresh_ctx(db, ex.organization_id, ex.user_id)
    try:
        provider = llm.get_provider()
    except llm.ProviderError as exc:
        raise Stop("failed", exc.code, exc.message) from None
    ex.provider, ex.model = provider.name, provider.model

    definition = AGENTS[ex.agent_slug]
    org = db.get(Organization, ex.organization_id)
    system = SYSTEM_PROMPT.format(name=definition.name, org=org.name, objective=definition.objective,
                                  instructions=definition.instructions)
    specs = [llm.ToolSpec(name=t, description=TOOLS[t].description, input_schema=schema_for(TOOLS[t]))
             for t in ex.tools]
    transcript: list[dict] = dec(ex, "transcript", ex.transcript_enc) or [
        provider.user_message(dec(ex, "task", ex.task_enc)["text"])]
    env = ToolEnv(db=db, ctx=ctx, department_id=department_id, policy=policy, agent_slug=ex.agent_slug,
                  execution_id=ex.id)
    if ex.agent_slug == SUPERVISOR and ex.parent_id is None:
        env.delegable = _delegable(db, ex.organization_id)
        env.delegate = lambda slug, task: _delegate(db, ex, slug, task, budget, root)
    return _Run(db, ex, root, budget, provider, policy, env, system, specs, transcript)


def _guard(r: _Run) -> None:
    _check_running(r.db, r.ex, r.root, r.budget)
    if r.ex.model_turns >= r.ex.limits["max_steps"]:
        raise Stop("limit_reached", "max_steps")
    if r.budget.tokens_used >= r.budget.tokens_limit:
        raise Stop("limit_reached", "max_tokens")
    limit = r.policy.monthly_token_limit
    if limit is not None and chat.month_tokens(r.db, r.ex.organization_id) >= limit:
        raise Stop("failed", "ai_budget_exhausted")


def _model_turn(r: _Run) -> llm.AgentTurn:
    ex = r.ex
    try:
        turn = r.provider.agent_turn(r.system, r.transcript, r.specs, get_settings().agent_max_tokens_per_turn)
    except llm.ProviderError as exc:
        _usage(r.db, ex, r.provider.name, r.provider.model, None, "error")
        raise Stop("failed", exc.code, exc.message) from None
    ex.model_turns += 1
    ex.input_tokens += turn.input_tokens
    ex.output_tokens += turn.output_tokens
    r.budget.tokens_used += turn.input_tokens + turn.output_tokens
    ex.model = turn.model
    _usage(r.db, ex, r.provider.name, turn.model, turn, "refused" if turn.stop_reason == "refusal" else "success")
    if turn.stop_reason == "refusal":
        raise Stop("failed", "refused")
    r.transcript.append(turn.message)
    return turn


def _loop(db: Session, ex: AgentExecution, budget: Budget, root: AgentExecution) -> str:
    r = _prepare(db, ex, budget, root)

    pending = dec(ex, "pending", ex.pending_enc)
    if pending:  # resume after a human decision
        outcomes = _process_calls(r, pending["calls"], [llm.ToolOutcome(**o) for o in pending["outcomes"]],
                                  pending.get("decided", {}))
        r.transcript.append(r.provider.tool_results_message(outcomes))
        ex.pending_enc = None
        _save_transcript(db, ex, r.transcript)

    while True:
        _guard(r)
        turn = _model_turn(r)
        text, n = redact(turn.text)
        ex.redactions += n
        if not turn.tool_calls:
            _save_transcript(db, ex, r.transcript)
            return text or "El agente terminó sin dar una respuesta."
        add_step(db, ex, "model", "ok", {"text": text, "calls": [c.name for c in turn.tool_calls]})
        if turn.stop_reason == "max_tokens":
            # Arguments may be cut off: never run them.
            outcomes = [llm.ToolOutcome(c.id, "La llamada llegó incompleta. Repítela con argumentos más breves.",
                                        True) for c in turn.tool_calls]
        else:
            outcomes = _process_calls(r, turn.tool_calls, [], {})
        r.transcript.append(r.provider.tool_results_message(outcomes))
        _save_transcript(db, ex, r.transcript)
        db.commit()


def _save_transcript(db: Session, ex: AgentExecution, transcript: list[dict]) -> None:
    ex.transcript_enc = enc(ex, "transcript", transcript)
    db.flush()


def _usage(db: Session, ex: AgentExecution, provider: str, model: str, turn: llm.AgentTurn | None,
           outcome: str) -> None:
    db.add(AiUsage(organization_id=ex.organization_id, user_id=ex.user_id, provider=provider, model=model,
                   input_tokens=turn.input_tokens if turn else 0, output_tokens=turn.output_tokens if turn else 0,
                   documents_sent=0, outcome=f"agent_{outcome}"[:20]))
    db.flush()


# ---------------------------------------------------------------- tool calls

def _as_call(c: Any) -> llm.ToolCall:
    return c if isinstance(c, llm.ToolCall) else llm.ToolCall(**c)


REJECTED = "El usuario no aprobó esta acción; no se ejecutó. No la vuelvas a proponer igual."


def _approval_gate(r: _Run, call: llm.ToolCall, decided: dict[str, str], outcomes: list[llm.ToolOutcome],
                   remaining: list[llm.ToolCall]) -> llm.ToolOutcome | None:
    """For write tools: pause for a decision, or report a rejection. None means: go ahead and run it."""
    decision = decided.get(call.id)
    if decision == "approved":
        return None
    if decision is not None:
        return llm.ToolOutcome(call.id, REJECTED)
    args = _validated(r.db, r.ex, r.env, call, r.budget)
    if isinstance(args, llm.ToolOutcome):
        return args
    _request_approval(r.db, r.ex, call, call.name, args, outcomes, remaining, r.transcript)
    raise Paused


def _process_calls(r: _Run, calls: list[Any], outcomes: list[llm.ToolOutcome],
                   decided: dict[str, str]) -> list[llm.ToolOutcome]:
    calls = [_as_call(c) for c in calls]
    done = {o.call_id for o in outcomes}
    for i, call in enumerate(calls):
        if call.id in done:
            continue
        tool = TOOLS.get(call.name) if call.name in r.ex.tools else None
        if tool is not None and tool.needs_approval:
            refusal = _approval_gate(r, call, decided, outcomes, calls[i:])
            if refusal is not None:
                outcomes.append(refusal)
                continue
        outcomes.append(_execute(r.db, r.ex, r.env, call, r.budget))
    return outcomes


def _deny(db: Session, ex: AgentExecution, call: llm.ToolCall, budget: Budget) -> llm.ToolOutcome:
    budget.denied += 1
    add_step(db, ex, "tool", "denied", {"summary": "Herramienta no permitida para este agente."},
             tool=call.name[:60] or "?")
    db.commit()
    audit.record(AUDIT_TOOL, "denied", agent_actor(ex), resource_type="agent_execution", resource_id=ex.id,
                 details={"agent": ex.agent_slug, "tool": call.name[:60]})
    audit.security_event("agent_tool_denied", "medium", org_id=ex.organization_id, user_id=ex.user_id,
                         details={"agent": ex.agent_slug, "tool": call.name[:60], "execution": ex.id})
    if budget.denied >= MAX_DENIED:
        audit.security_event("agent_execution_blocked", "high", org_id=ex.organization_id, user_id=ex.user_id,
                             details={"agent": ex.agent_slug, "execution": ex.id})
        raise Stop("blocked", "blocked")
    return llm.ToolOutcome(call.id, "Herramienta no permitida. Usa solo las herramientas disponibles.", True)


def _validated(db: Session, ex: AgentExecution, env: ToolEnv, call: llm.ToolCall,
               budget: Budget) -> Any | llm.ToolOutcome:
    """Allowed tool + current permissions + valid arguments, or an outcome explaining the refusal."""
    tool = TOOLS.get(call.name)
    if tool is None or call.name not in ex.tools:
        return _deny(db, ex, call, budget)
    env.ctx, env.department_id, _ = fresh_ctx(db, ex.organization_id, ex.user_id)
    missing = [p for p in tool.permissions if p not in env.ctx.permissions]
    if missing:
        add_step(db, ex, "tool", "denied", {"summary": "El usuario no tiene permiso para esta herramienta."},
                 tool=tool.name)
        audit.record(AUDIT_TOOL, "denied", agent_actor(ex), resource_type="agent_execution", resource_id=ex.id,
                     details={"agent": ex.agent_slug, "tool": tool.name, "required": missing})
        return llm.ToolOutcome(call.id, "El usuario no tiene permiso para usar esta herramienta.", True)
    try:
        return tool.args.model_validate(call.input if isinstance(call.input, dict) else {})
    except ValidationError as exc:
        budget.invalid += 1
        problems = "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'argumentos'}: {e['msg']}"
                             for e in exc.errors()[:8])
        add_step(db, ex, "tool", "error", {"summary": "Argumentos no válidos."}, tool=tool.name)
        if budget.invalid >= MAX_INVALID:
            raise Stop("failed", "invalid_calls") from None
        return llm.ToolOutcome(call.id, f"Argumentos no válidos: {problems}"[:2000], True)


def _execute(db: Session, ex: AgentExecution, env: ToolEnv, call: llm.ToolCall, budget: Budget) -> llm.ToolOutcome:
    if ex.tool_calls >= ex.limits["max_tool_calls"]:
        raise Stop("limit_reached", "max_tool_calls")
    ex.tool_calls += 1
    args = _validated(db, ex, env, call, budget)
    if isinstance(args, llm.ToolOutcome):
        return args
    tool = TOOLS[call.name]
    started = time.monotonic()
    shown_args = args.model_dump(mode="json")
    db.commit()  # progress and usage so far are kept even if the tool breaks the session
    try:
        result: ToolResult = tool.handler(env, args)
    except ToolError as exc:
        add_step(db, ex, "tool", "error", {"args": shown_args, "summary": str(exc)}, tool=tool.name,
                 duration_ms=int((time.monotonic() - started) * 1000))
        _audit_tool(ex, tool.name, "failure", {})
        return llm.ToolOutcome(call.id, str(exc), True)
    except Stop:
        raise
    except Exception:
        log.exception("agent tool failed tool=%s execution=%s", tool.name, ex.id)
        db.rollback()
        add_step(db, ex, "tool", "error", {"args": shown_args, "summary": "Error interno de la herramienta."},
                 tool=tool.name)
        _audit_tool(ex, tool.name, "failure", {})
        return llm.ToolOutcome(call.id, "Error interno de la herramienta. Intenta otra cosa.", True)
    content = json.dumps(result.data, ensure_ascii=False, default=str)
    content, n = redact(content)
    ex.redactions += n
    if len(content) > MAX_RESULT_CHARS:
        content = content[:MAX_RESULT_CHARS] + " …[resultado recortado]"
    detail = {"args": shown_args, "summary": result.summary}
    if result.artifact:
        detail["artifact"] = result.artifact
    add_step(db, ex, "delegation" if tool.name == "delegar_tarea" else "tool", "ok", detail, tool=tool.name,
             duration_ms=int((time.monotonic() - started) * 1000))
    db.commit()
    _audit_tool(ex, tool.name, "success", result.audit)
    return llm.ToolOutcome(call.id, content)


def _audit_tool(ex: AgentExecution, tool: str, outcome: str, extra: dict) -> None:
    audit.record(AUDIT_TOOL, outcome, agent_actor(ex), resource_type="agent_execution", resource_id=ex.id,
                 details={"agent": ex.agent_slug, "tool": tool, **extra})


def _request_approval(db: Session, ex: AgentExecution, call: llm.ToolCall, tool: str, args: Any,
                      outcomes: list[llm.ToolOutcome], remaining: list[llm.ToolCall], transcript: list[dict]) -> None:
    shown = args.model_dump(mode="json")
    step = add_step(db, ex, "approval", "pending", {"args": shown, "summary": "Esperando su aprobación."}, tool=tool)
    approval = AgentApproval(organization_id=ex.organization_id, execution_id=ex.id, user_id=ex.user_id,
                             step_id=step.id, tool=tool, args_enc="",
                             expires_at=utcnow() + timedelta(hours=get_settings().agent_approval_hours))
    db.add(approval)
    db.flush()
    approval.args_enc = enc(ex, f"approval:{approval.id}", {"call_id": call.id, "args": shown})
    ex.pending_enc = enc(ex, "pending", {
        "outcomes": [o.__dict__ for o in outcomes],
        "calls": [{"id": c.id, "name": c.name, "input": c.input} for c in remaining],
        "decided": {}})
    _save_transcript(db, ex, transcript)
    ex.status = "awaiting_approval"
    db.commit()
    audit.record("agents.approval_requested", "success", agent_actor(ex), resource_type="agent_execution",
                 resource_id=ex.id, details={"agent": ex.agent_slug, "tool": tool, "approval": approval.id})


# ---------------------------------------------------------------- delegation

def _delegable(db: Session, org_id: str) -> tuple[str, ...]:
    rows = {a.slug: a for a in db.scalars(select(Agent).where(Agent.organization_id == org_id))}
    return tuple(slug for slug, d in AGENTS.items()
                 if slug != SUPERVISOR and d.available and (rows.get(slug) is None or rows[slug].enabled))


def child_tools(cfg_tools: list[str]) -> list[str]:
    """Delegated agents can only read: no writes (no approvals inside delegations) and no delegation."""
    return [t for t in cfg_tools if t in TOOLS and not TOOLS[t].needs_approval and t != "delegar_tarea"]


def _delegate(db: Session, parent: AgentExecution, slug: str, task: str, budget: Budget,
              root: AgentExecution) -> str:
    from app.services import agents as agents_service  # avoid an import cycle

    cfg = agents_service.config_for(db, parent.organization_id, slug)
    child = AgentExecution(organization_id=parent.organization_id, agent_slug=slug, user_id=parent.user_id,
                           parent_id=parent.id, status="running", task_enc="", started_at=utcnow(),
                           limits={"max_steps": cfg.max_steps, "max_tool_calls": cfg.max_tool_calls,
                                   "max_tokens": cfg.max_tokens},
                           tools=child_tools(cfg.tools))
    db.add(child)
    db.flush()
    child.task_enc = enc(child, "task", {"text": task})
    db.commit()
    child_budget = Budget(deadline=budget.deadline,
                          tokens_limit=max(0, min(cfg.max_tokens, budget.tokens_limit - budget.tokens_used)))
    try:
        answer = _loop(db, child, child_budget, root=root)
    except Stop as stop:
        _finish(db, child, stop.status, stop.code, None, stop.message)
        budget.tokens_used += child_budget.tokens_used
        if stop.code in ("cancelled", "timeout", "user_inactive", "ai_disabled", "ai_budget_exhausted"):
            raise
        raise ToolError(f"El agente {slug} no pudo completar la subtarea: {stop.message}") from None
    _finish(db, child, "completed", None, answer)
    budget.tokens_used += child_budget.tokens_used
    return answer
