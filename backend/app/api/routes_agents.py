"""Agents (phase 5). Organization and user come from the session; an execution is only ever
returned to the user who launched it."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import runtime
from app.agents.catalog import AGENTS
from app.agents.tools import TOOLS
from app.api.deps import AuthContext, require
from app.api.routes_analytics import _export
from app.core.errors import not_found
from app.db.session import get_db
from app.models import AgentApproval, AgentExecution, AgentStep, User
from app.schemas.agents import (ActivityOut, AgentConfigIn, AgentOut, AgentsStatusOut, ApprovalOut, ChildOut,
                                DecisionIn, ExecutionDetail, ExecutionOut, LaunchIn, LimitsOut, StepOut, ToolOut)
from app.schemas.analytics import QuerySpec
from app.services import agents, chat, datasets

router = APIRouter(prefix="/api/agents", tags=["agents"])


def _tool(name: str) -> ToolOut:
    t = TOOLS[name]
    return ToolOut(name=t.name, label=t.label, description=t.description, kind=t.kind,
                   needs_approval=t.needs_approval)


def _agent_out(d, cfg) -> AgentOut:
    return AgentOut(slug=d.slug, name=d.name, objective=d.objective, available=d.available,
                    unavailable_reason=d.unavailable_reason, enabled=cfg.enabled and d.available,
                    tools=[_tool(t) for t in agents.effective_tools(d, cfg)],
                    ceiling_tools=[_tool(t) for t in d.tools],
                    limits=LimitsOut(max_steps=cfg.max_steps, max_tool_calls=cfg.max_tool_calls,
                                     max_tokens=cfg.max_tokens),
                    ceiling=LimitsOut(max_steps=d.ceiling.max_steps, max_tool_calls=d.ceiling.max_tool_calls,
                                      max_tokens=d.ceiling.max_tokens))


@router.get("/status", response_model=AgentsStatusOut)
def status(ctx: AuthContext = Depends(require("agents:use")), db: Session = Depends(get_db)):
    policy = chat.ai_settings(db, ctx.org.id)
    db.commit()
    pending = len(agents.pending_approvals(db, ctx.actor_ctx()))
    return AgentsStatusOut(ai_enabled=policy.enabled, pending_approvals=pending)


@router.get("", response_model=list[AgentOut])
def list_agents(ctx: AuthContext = Depends(require("agents:use")), db: Session = Depends(get_db)):
    return [_agent_out(d, cfg) for d, cfg in agents.all_configs(db, ctx.org.id)]


@router.patch("/{slug}", response_model=AgentOut)
def configure_agent(slug: str, body: AgentConfigIn, ctx: AuthContext = Depends(require("agents:manage")),
                    db: Session = Depends(get_db)):
    d, cfg = agents.update_config(db, ctx.actor_ctx(), slug, agents.ConfigChange(**body.model_dump()))
    return _agent_out(d, cfg)


# ---------------------------------------------------------------- executions

def _title(ex: AgentExecution) -> str:
    text = runtime.dec(ex, "task", ex.task_enc)["text"]
    first = " ".join(text.split())
    return first[:117] + "…" if len(first) > 120 else first


def _pending_counts(db: Session, ids: list[str]) -> dict[str, int]:
    if not ids:
        return {}
    return dict(db.execute(select(AgentApproval.execution_id, func.count())
                           .where(AgentApproval.execution_id.in_(ids), AgentApproval.status == "pending")
                           .group_by(AgentApproval.execution_id)).all())


def _summary(ex: AgentExecution, pending: int) -> dict:
    return dict(id=ex.id, agent_slug=ex.agent_slug, agent_name=AGENTS[ex.agent_slug].name, title=_title(ex),
                status=ex.status, error_code=ex.error_code, created_at=ex.created_at, started_at=ex.started_at,
                finished_at=ex.finished_at, model_turns=ex.model_turns, tool_calls=ex.tool_calls,
                tokens=ex.input_tokens + ex.output_tokens, pending_approvals=pending)


def _steps(db: Session, ex: AgentExecution) -> list[StepOut]:
    approvals = agents.approvals_for(db, ex)
    out = []
    for st, d in agents.steps(db, ex):
        artifact = d.get("artifact") or {}
        out.append(StepOut(id=st.id, seq=st.seq, kind=st.kind, tool=st.tool,
                           tool_label=TOOLS[st.tool].label if st.tool in TOOLS else st.tool, status=st.status,
                           created_at=st.created_at, duration_ms=st.duration_ms, text=d.get("text"),
                           summary=d.get("summary"), args=d.get("args"), calls=d.get("calls"),
                           report_title=artifact.get("title") if artifact.get("type") == "report_pdf" else None,
                           approval_id=approvals[st.id].id if st.id in approvals else None))
    return out


def _result(ex: AgentExecution) -> str | None:
    r = runtime.dec(ex, "result", ex.result_enc)
    return r["text"] if r else None


def _detail(db: Session, ex: AgentExecution) -> ExecutionDetail:
    kids = agents.children(db, ex)
    counts = _pending_counts(db, [ex.id])
    message = None
    if ex.error_code:
        last = next((s for s in reversed(_steps(db, ex)) if s.kind == "error"), None)
        message = last.text if last else runtime.ERROR_TEXT.get(ex.error_code)
    return ExecutionDetail(
        **_summary(ex, counts.get(ex.id, 0)), task=runtime.dec(ex, "task", ex.task_enc)["text"], result=_result(ex),
        error_message=message, tools=[_tool(t) for t in ex.tools if t in TOOLS], limits=LimitsOut(**ex.limits),
        provider=ex.provider, model=ex.model, redactions=ex.redactions, steps=_steps(db, ex),
        children=[ChildOut(**_summary(k, 0), task=runtime.dec(k, "task", k.task_enc)["text"], result=_result(k),
                           steps=_steps(db, k)) for k in kids])


@router.post("/{slug}/executions", response_model=ExecutionDetail, status_code=201)
def launch(slug: str, body: LaunchIn, ctx: AuthContext = Depends(require("agents:use")),
           db: Session = Depends(get_db)):
    ex = agents.launch(db, ctx.actor_ctx(), slug, body.task)
    return _detail(db, ex)


@router.get("/executions", response_model=list[ExecutionOut])
def list_executions(ctx: AuthContext = Depends(require("agents:use")), db: Session = Depends(get_db)):
    items = agents.list_executions(db, ctx.actor_ctx())
    counts = _pending_counts(db, [e.id for e in items])
    return [ExecutionOut(**_summary(e, counts.get(e.id, 0))) for e in items]


@router.get("/executions/{execution_id}", response_model=ExecutionDetail)
def get_execution(execution_id: str, ctx: AuthContext = Depends(require("agents:use")),
                  db: Session = Depends(get_db)):
    agents.expire_approvals(db, ctx.org.id)
    return _detail(db, agents.get_execution(db, ctx.actor_ctx(), execution_id))


@router.post("/executions/{execution_id}/cancel", response_model=ExecutionDetail)
def cancel_execution(execution_id: str, ctx: AuthContext = Depends(require("agents:use")),
                     db: Session = Depends(get_db)):
    return _detail(db, agents.cancel(db, ctx.actor_ctx(), execution_id))


@router.get("/executions/{execution_id}/steps/{step_id}/report")
def download_report(execution_id: str, step_id: int, ctx: AuthContext = Depends(require("agents:use", "analytics:use")),
                    db: Session = Depends(get_db)):
    """The PDF an agent prepared, generated now with the user's current permissions."""
    ex = agents.get_execution(db, ctx.actor_ctx(), execution_id)
    step = db.get(AgentStep, step_id)
    owner = db.get(AgentExecution, step.execution_id) if step is not None else None
    if owner is None or not (owner.id == ex.id or owner.parent_id == ex.id):
        raise not_found("Informe")
    artifact = runtime.dec(owner, "step", step.detail_enc).get("artifact") or {}
    if artifact.get("type") != "report_pdf":
        raise not_found("Informe")
    ds = datasets.get_dataset(db, ctx.actor_ctx(), ctx.membership.department_id, artifact["dataset_id"])
    return _export(db, ctx, ds, artifact["title"], QuerySpec.model_validate(artifact["spec"]), artifact["chart"],
                   "pdf", ("agent_execution", ex.id))


# ---------------------------------------------------------------- approvals

@router.get("/approvals", response_model=list[ApprovalOut])
def list_approvals(ctx: AuthContext = Depends(require("agents:use")), db: Session = Depends(get_db)):
    return [ApprovalOut(id=ap.id, execution_id=ex.id, execution_title=_title(ex),
                        agent_name=AGENTS[ex.agent_slug].name, tool=ap.tool,
                        tool_label=TOOLS[ap.tool].label if ap.tool in TOOLS else ap.tool, args=args,
                        requested_at=ap.requested_at, expires_at=ap.expires_at)
            for ap, ex, args in agents.pending_approvals(db, ctx.actor_ctx())]


@router.post("/approvals/{approval_id}", response_model=ExecutionDetail)
def decide(approval_id: str, body: DecisionIn, ctx: AuthContext = Depends(require("agents:use")),
           db: Session = Depends(get_db)):
    return _detail(db, agents.decide(db, ctx.actor_ctx(), approval_id, body.approve, body.note))


# ---------------------------------------------------------------- administration

@router.get("/activity", response_model=list[ActivityOut])
def activity(ctx: AuthContext = Depends(require("agents:manage")), db: Session = Depends(get_db)):
    items = agents.org_activity(db, ctx.org.id)
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_({e.user_id for e in items})))
                 .all()) if items else {}
    return [ActivityOut(id=e.id, agent_slug=e.agent_slug, agent_name=AGENTS[e.agent_slug].name,
                        user_name=names.get(e.user_id), parent_id=e.parent_id, status=e.status,
                        error_code=e.error_code, created_at=e.created_at, finished_at=e.finished_at,
                        model_turns=e.model_turns, tool_calls=e.tool_calls, tokens=e.input_tokens + e.output_tokens)
            for e in items]

