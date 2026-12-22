from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.schemas.common import OutModel, StrictModel


class AgentsStatusOut(OutModel):
    ai_enabled: bool
    pending_approvals: int


class ToolOut(OutModel):
    name: str
    label: str
    description: str
    kind: Literal["read", "write"]
    needs_approval: bool


class LimitsOut(OutModel):
    max_steps: int
    max_tool_calls: int
    max_tokens: int


class AgentOut(OutModel):
    slug: str
    name: str
    objective: str
    available: bool
    unavailable_reason: str | None
    enabled: bool
    tools: list[ToolOut]              # what it may use in this organization
    ceiling_tools: list[ToolOut]      # the most it could ever use
    limits: LimitsOut
    ceiling: LimitsOut


class AgentConfigIn(StrictModel):
    enabled: bool | None = None
    tools: list[str] | None = Field(default=None, max_length=20)
    max_steps: int | None = Field(default=None, ge=1, le=100)
    max_tool_calls: int | None = Field(default=None, ge=1, le=100)
    max_tokens: int | None = Field(default=None, ge=1000, le=10_000_000)


class LaunchIn(StrictModel):
    task: str = Field(min_length=1, max_length=4000)


class StepOut(OutModel):
    id: int
    seq: int
    kind: str
    tool: str | None
    tool_label: str | None
    status: str
    created_at: datetime
    duration_ms: int | None
    text: str | None = None
    summary: str | None = None
    args: dict[str, Any] | None = None
    calls: list[str] | None = None
    report_title: str | None = None
    approval_id: str | None = None


class ExecutionOut(OutModel):
    id: str
    agent_slug: str
    agent_name: str
    title: str
    status: str
    error_code: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    model_turns: int
    tool_calls: int
    tokens: int
    pending_approvals: int


class ChildOut(ExecutionOut):
    task: str
    result: str | None
    steps: list[StepOut]


class ExecutionDetail(ExecutionOut):
    task: str
    result: str | None
    error_message: str | None
    tools: list[ToolOut]
    limits: LimitsOut
    provider: str | None
    model: str | None
    redactions: int
    steps: list[StepOut]
    children: list[ChildOut]


class ApprovalOut(OutModel):
    id: str
    execution_id: str
    execution_title: str
    agent_name: str
    tool: str
    tool_label: str
    args: dict[str, Any]
    requested_at: datetime
    expires_at: datetime


class DecisionIn(StrictModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


class ActivityOut(OutModel):
    """Organization activity for administrators: metadata only, never task, data or answers."""
    id: str
    agent_slug: str
    agent_name: str
    user_name: str | None
    parent_id: str | None
    status: str
    error_code: str | None
    created_at: datetime
    finished_at: datetime | None
    model_turns: int
    tool_calls: int
    tokens: int
