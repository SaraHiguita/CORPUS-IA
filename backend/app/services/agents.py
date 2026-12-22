"""Agents (phase 5): configuration per organization, launching executions, approvals, cancellation.

Who sees what:
- An execution (task, steps, result) is visible only to the user who launched it.
- ``agents:manage`` holders configure agents and see the organization's activity as metadata
  (agent, person, status, counts) without task, data or answers.
- Only the user who launched an execution decides on its approvals.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import runtime
from app.agents.catalog import AGENTS, AgentDef
from app.agents.tools import TOOLS
from app.core.config import get_settings
from app.core.errors import AppError, not_found
from app.core.ratelimit import limiter
from app.core.security import utcnow
from app.models import Agent, AgentApproval, AgentExecution, AgentStep
from app.models.agents import ACTIVE_STATUS
from app.services import audit, chat
from app.services.organizations import ActorCtx

MAX_TASK_CHARS = 4000


# ---------------------------------------------------------------- configuration

def config_for(db: Session, org_id: str, slug: str) -> Agent:
    """The organization's settings for an agent, created from the catalog defaults on first use."""
    d = AGENTS.get(slug)
    if d is None:
        raise not_found("Agente")
    row = db.scalar(select(Agent).where(Agent.organization_id == org_id, Agent.slug == slug))
    if row is None:
        row = Agent(organization_id=org_id, slug=slug, enabled=d.available, tools=list(d.tools),
                    max_steps=d.default.max_steps, max_tool_calls=d.default.max_tool_calls,
                    max_tokens=d.default.max_tokens)
        db.add(row)
        db.flush()
    return row


def all_configs(db: Session, org_id: str) -> list[tuple[AgentDef, Agent]]:
    out = [(d, config_for(db, org_id, slug)) for slug, d in AGENTS.items()]
    db.commit()
    return out


def effective_tools(d: AgentDef, cfg: Agent) -> list[str]:
    """Never more than the catalog ceiling, whatever the stored configuration says."""
    return [t for t in d.tools if t in cfg.tools and t in TOOLS]


@dataclass
class ConfigChange:
    enabled: bool | None = None
    tools: list[str] | None = None
    max_steps: int | None = None
    max_tool_calls: int | None = None
    max_tokens: int | None = None


def update_config(db: Session, ctx: ActorCtx, slug: str, change: ConfigChange) -> tuple[AgentDef, Agent]:
    d = AGENTS.get(slug)
    if d is None:
        raise not_found("Agente")
    cfg = config_for(db, ctx.org_id, slug)

    def reject(message: str) -> AppError:
        audit.record("agents.configure", "denied", ctx.actor(), resource_type="agent", resource_id=slug,
                     details={"reason": message})
        return AppError(422, "agent_limit", message)

    if change.enabled and not d.available:
        raise reject(d.unavailable_reason or "Este agente no está disponible.")
    if change.tools is not None:
        extra = sorted(set(change.tools) - set(d.tools))
        if extra:
            raise reject("Ese agente no puede usar: " + ", ".join(extra) + ".")
    for field, top in (("max_steps", d.ceiling.max_steps), ("max_tool_calls", d.ceiling.max_tool_calls),
                       ("max_tokens", d.ceiling.max_tokens)):
        value = getattr(change, field)
        if value is not None and not 1 <= value <= top:
            raise reject(f"El límite «{field}» debe estar entre 1 y {top:,}.".replace(",", "."))

    changes = {}
    if change.enabled is not None:
        cfg.enabled = change.enabled
        changes["enabled"] = change.enabled
    if change.tools is not None:
        cfg.tools = [t for t in d.tools if t in change.tools]
        changes["tools"] = cfg.tools
    for field in ("max_steps", "max_tool_calls", "max_tokens"):
        value = getattr(change, field)
        if value is not None:
            setattr(cfg, field, value)
            changes[field] = value
    cfg.updated_by = ctx.user_id
    db.commit()
    audit.record("agents.configure", "success", ctx.actor(), resource_type="agent", resource_id=slug,
                 details=changes)
    return d, cfg


# ---------------------------------------------------------------- executions

def launch(db: Session, ctx: ActorCtx, slug: str, task: str) -> AgentExecution:
    s = get_settings()
    d = AGENTS.get(slug)
    if d is None:
        raise not_found("Agente")
    cfg = config_for(db, ctx.org_id, slug)
    if not d.available:
        raise AppError(409, "agent_unavailable", d.unavailable_reason or "Este agente no está disponible.")
    if not cfg.enabled:
        raise AppError(409, "agent_disabled", "Un administrador desactivó este agente.")
    policy = chat.ai_settings(db, ctx.org_id)
    if not policy.enabled:
        db.commit()
        raise AppError(409, "ai_disabled", "Los agentes necesitan el proveedor de IA y la organización aún no lo ha "
                                           "autorizado. Un propietario debe hacerlo en Administración › IA.")
    if policy.monthly_token_limit is not None and chat.month_tokens(db, ctx.org_id) >= policy.monthly_token_limit:
        raise AppError(429, "ai_budget_exhausted", "La organización alcanzó su límite mensual de uso de IA.")
    text = task.strip()
    if not text:
        raise AppError(400, "empty_task", "Describa la tarea.")
    active = db.scalar(select(func.count()).select_from(AgentExecution).where(
        AgentExecution.user_id == ctx.user_id, AgentExecution.organization_id == ctx.org_id,
        AgentExecution.parent_id.is_(None), AgentExecution.status.in_(ACTIVE_STATUS)))
    if active >= s.agent_user_active:
        raise AppError(429, "too_many_active", f"Ya tiene {active} tareas en curso. Espere a que terminen o "
                                               "cancele alguna.")
    if not limiter.hit(f"agents:{ctx.user_id}", s.agent_user_launches, s.agent_user_window_seconds):
        raise AppError(429, "rate_limited", "Ha encargado demasiadas tareas. Espere unos minutos.")

    tools = effective_tools(d, cfg)
    ex = AgentExecution(organization_id=ctx.org_id, agent_slug=slug, user_id=ctx.user_id, status="queued",
                        task_enc="", tools=tools,
                        limits={"max_steps": cfg.max_steps, "max_tool_calls": cfg.max_tool_calls,
                                "max_tokens": cfg.max_tokens})
    db.add(ex)
    db.flush()
    ex.task_enc = runtime.enc(ex, "task", {"text": text})
    db.commit()
    audit.record("agents.launch", "success", ctx.actor(), resource_type="agent_execution", resource_id=ex.id,
                 details={"agent": slug, "tools": tools})
    runtime.submit(ex.id)
    db.expire_all()
    return db.get(AgentExecution, ex.id)


def get_execution(db: Session, ctx: ActorCtx, execution_id: str) -> AgentExecution:
    ex = db.scalar(select(AgentExecution).where(AgentExecution.id == execution_id,
                                                AgentExecution.organization_id == ctx.org_id,
                                                AgentExecution.user_id == ctx.user_id))
    if ex is None:
        raise not_found("Ejecución")
    return ex


def list_executions(db: Session, ctx: ActorCtx) -> list[AgentExecution]:
    expire_approvals(db, ctx.org_id)
    return list(db.scalars(select(AgentExecution).where(
        AgentExecution.organization_id == ctx.org_id, AgentExecution.user_id == ctx.user_id,
        AgentExecution.parent_id.is_(None)).order_by(AgentExecution.created_at.desc()).limit(100)))


def children(db: Session, ex: AgentExecution) -> list[AgentExecution]:
    return list(db.scalars(select(AgentExecution).where(AgentExecution.parent_id == ex.id)
                           .order_by(AgentExecution.created_at)))


def steps(db: Session, ex: AgentExecution) -> list[tuple[AgentStep, dict]]:
    rows = db.scalars(select(AgentStep).where(AgentStep.execution_id == ex.id).order_by(AgentStep.seq))
    return [(st, runtime.dec(ex, "step", st.detail_enc)) for st in rows]


def org_activity(db: Session, org_id: str) -> list[AgentExecution]:
    """Metadata only (the caller must not expose task, steps or result)."""
    return list(db.scalars(select(AgentExecution).where(AgentExecution.organization_id == org_id)
                           .order_by(AgentExecution.created_at.desc()).limit(200)))


def cancel(db: Session, ctx: ActorCtx, execution_id: str) -> AgentExecution:
    ex = get_execution(db, ctx, execution_id)
    if ex.parent_id is not None:
        raise AppError(409, "child_execution", "Cancele la tarea principal del supervisor.")
    if ex.status not in ACTIVE_STATUS:
        raise AppError(409, "not_active", "La ejecución ya terminó.")
    if ex.status == "running":
        ex.cancel_requested = True   # the runtime stops before its next step
    else:
        for ap in db.scalars(select(AgentApproval).where(AgentApproval.execution_id == ex.id,
                                                         AgentApproval.status == "pending")):
            ap.status, ap.decided_at, ap.decided_by = "rejected", utcnow(), ctx.user_id
        ex.status, ex.error_code, ex.finished_at, ex.pending_enc = "cancelled", "cancelled", utcnow(), None
        runtime.add_step(db, ex, "error", "error", {"text": "Ejecución cancelada por el usuario."})
    db.commit()
    audit.record("agents.cancel", "success", ctx.actor(), resource_type="agent_execution", resource_id=ex.id)
    return ex


# ---------------------------------------------------------------- approvals

def expire_approvals(db: Session, org_id: str) -> None:
    now = utcnow()
    for ap in db.scalars(select(AgentApproval).where(AgentApproval.organization_id == org_id,
                                                     AgentApproval.status == "pending",
                                                     AgentApproval.expires_at < now)):
        ap.status = "expired"
        step = db.get(AgentStep, ap.step_id)
        if step is not None:
            step.status = "expired"
        ex = db.get(AgentExecution, ap.execution_id)
        if ex is not None and ex.status == "awaiting_approval":
            ex.status, ex.error_code, ex.finished_at, ex.pending_enc = "failed", "approval_expired", now, None
            runtime.add_step(db, ex, "error", "error", {"text": runtime.ERROR_TEXT["approval_expired"]})
    db.commit()


def pending_approvals(db: Session, ctx: ActorCtx) -> list[tuple[AgentApproval, AgentExecution, dict]]:
    expire_approvals(db, ctx.org_id)
    rows = db.execute(select(AgentApproval, AgentExecution)
                      .join(AgentExecution, AgentExecution.id == AgentApproval.execution_id)
                      .where(AgentApproval.organization_id == ctx.org_id, AgentApproval.user_id == ctx.user_id,
                             AgentApproval.status == "pending")
                      .order_by(AgentApproval.requested_at)).all()
    return [(ap, ex, runtime.dec(ex, f"approval:{ap.id}", ap.args_enc)["args"]) for ap, ex in rows]


def approvals_for(db: Session, ex: AgentExecution) -> dict[int, AgentApproval]:
    return {ap.step_id: ap for ap in db.scalars(select(AgentApproval).where(AgentApproval.execution_id == ex.id))}


def decide(db: Session, ctx: ActorCtx, approval_id: str, approve: bool, note: str | None) -> AgentExecution:
    expire_approvals(db, ctx.org_id)
    ap = db.scalar(select(AgentApproval).where(AgentApproval.id == approval_id,
                                               AgentApproval.organization_id == ctx.org_id,
                                               AgentApproval.user_id == ctx.user_id))
    if ap is None:
        raise not_found("Aprobación")
    if ap.status != "pending":
        raise AppError(409, "already_decided", "Esta solicitud ya fue resuelta o venció.")
    ex = db.get(AgentExecution, ap.execution_id)
    if ex.status != "awaiting_approval":
        raise AppError(409, "not_waiting", "La ejecución ya no espera esta aprobación.")

    decision = "approved" if approve else "rejected"
    ap.status, ap.decided_by, ap.decided_at = decision, ctx.user_id, utcnow()
    ap.note = (note or "").strip()[:500] or None
    step = db.get(AgentStep, ap.step_id)
    if step is not None:
        step.status = decision
    call_id = runtime.dec(ex, f"approval:{ap.id}", ap.args_enc)["call_id"]
    pending = runtime.dec(ex, "pending", ex.pending_enc) or {"outcomes": [], "calls": [], "decided": {}}
    pending.setdefault("decided", {})[call_id] = decision
    ex.pending_enc = runtime.enc(ex, "pending", pending)
    ex.status = "queued"
    db.commit()
    audit.record("agents.approval", "success", ctx.actor(), resource_type="agent_execution", resource_id=ex.id,
                 details={"approval": ap.id, "tool": ap.tool, "decision": decision})
    runtime.submit(ex.id)
    db.expire_all()
    return db.get(AgentExecution, ex.id)
