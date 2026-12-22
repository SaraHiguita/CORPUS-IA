from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    """Input models reject unknown fields (prevents mass assignment, e.g. organization_id)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class OutModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Message(BaseModel):
    status: str = "ok"
    message: str | None = None
