"""Phase 5: specialized agents, their executions, steps and human approvals.

What an agent *is* (objective, instructions, the maximum set of tools) lives in code
(``app/agents/catalog.py``); this table only stores what an organization may *narrow*:
enable or disable it, remove tools, lower limits. Nothing here can widen an agent.

Task, result, transcript, step details and approval arguments are business data and are
encrypted at rest (AES-256-GCM) with AAD bound to the organization and the execution.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, Enum, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.core.security import utcnow
from app.models.base import Base, DateTime, IdMixin, OrgScopedMixin, TimestampMixin

EXECUTION_STATUS = ("queued", "running", "awaiting_approval", "completed", "failed", "cancelled", "blocked",
                    "limit_reached", "interrupted")
ACTIVE_STATUS = ("queued", "running", "awaiting_approval")


class Agent(IdMixin, OrgScopedMixin, Base):
    __tablename__ = "agents"
    __table_args__ = (UniqueConstraint("organization_id", "slug"),)

    slug: Mapped[str] = mapped_column(String(40), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    tools: Mapped[list] = mapped_column(JSON, nullable=False)            # subset of the catalog ceiling
    max_steps: Mapped[int] = mapped_column(Integer, nullable=False)      # model turns per run
    max_tool_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    max_tokens: Mapped[int] = mapped_column(Integer, nullable=False)     # input + output per run
    updated_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class AgentExecution(IdMixin, TimestampMixin, OrgScopedMixin, Base):
    """One run of one agent on behalf of one user. Visible in full only to that user."""

    __tablename__ = "agent_executions"
    __table_args__ = (Index("ix_agent_executions_user_status", "user_id", "status"),)

    agent_slug: Mapped[str] = mapped_column(String(40), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    parent_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("agent_executions.id", ondelete="CASCADE"),
                                                  nullable=True, index=True)
    status: Mapped[str] = mapped_column(Enum(*EXECUTION_STATUS, name="agent_execution_status"), nullable=False)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    task_enc: Mapped[str] = mapped_column(LONGTEXT, nullable=False)
    result_enc: Mapped[str | None] = mapped_column(LONGTEXT, nullable=True)
    # Provider-native messages (replayed unchanged) and calls waiting for a human decision.
    transcript_enc: Mapped[str | None] = mapped_column(LONGTEXT, nullable=True)
    pending_enc: Mapped[str | None] = mapped_column(LONGTEXT, nullable=True)
    # Limits frozen at launch (a later configuration change does not affect a running execution).
    limits: Mapped[dict] = mapped_column(JSON, nullable=False)
    tools: Mapped[list] = mapped_column(JSON, nullable=False)
    model_turns: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    redactions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    provider: Mapped[str | None] = mapped_column(String(40), nullable=True)
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AgentStep(OrgScopedMixin, Base):
    """Activity log of an execution, shown to its user as a timeline."""

    __tablename__ = "agent_steps"
    __table_args__ = (Index("ix_agent_steps_execution_seq", "execution_id", "seq"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    execution_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_executions.id", ondelete="CASCADE"),
                                              nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    kind: Mapped[str] = mapped_column(Enum("model", "tool", "approval", "delegation", "final", "error",
                                           name="agent_step_kind"), nullable=False)
    tool: Mapped[str | None] = mapped_column(String(60), nullable=True)
    status: Mapped[str] = mapped_column(Enum("ok", "error", "denied", "pending", "approved", "rejected", "expired",
                                             name="agent_step_status"), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # {"text": ..., "args": {...}, "summary": ..., "artifact": {...}, "child_id": ...}
    detail_enc: Mapped[str] = mapped_column(LONGTEXT, nullable=False)


class AgentApproval(IdMixin, OrgScopedMixin, Base):
    """A write operation proposed by an agent. Nothing happens until its user approves it."""

    __tablename__ = "agent_approvals"

    execution_id: Mapped[str] = mapped_column(String(36), ForeignKey("agent_executions.id", ondelete="CASCADE"),
                                              nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    step_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("agent_steps.id", ondelete="CASCADE"), nullable=False)
    tool: Mapped[str] = mapped_column(String(60), nullable=False)
    args_enc: Mapped[str] = mapped_column(LONGTEXT, nullable=False)
    status: Mapped[str] = mapped_column(Enum("pending", "approved", "rejected", "expired", name="agent_approval_status"),
                                        default="pending", nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    decided_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
