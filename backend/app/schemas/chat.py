from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import OutModel, StrictModel


class MessageIn(StrictModel):
    conversation_id: str | None = Field(default=None, max_length=36)
    content: str = Field(min_length=1, max_length=20_000)
    use_documents: bool = True
    attachments: list[str] = Field(default_factory=list, max_length=5)
    knowledge_base_id: str | None = Field(default=None, max_length=36)


class RenameIn(StrictModel):
    title: str = Field(min_length=1, max_length=120)


class ChatStatusOut(OutModel):
    enabled: bool
    allow_documents: bool
    provider: str
    model: str
    searchable_documents: int


class ConversationOut(OutModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetailOut(ConversationOut):
    messages: list[dict]


class AiSettingsIn(StrictModel):
    enabled: bool | None = None
    allow_documents: bool | None = None
    max_classification: Literal["publico", "interno", "confidencial"] | None = None
    monthly_token_limit: int | None = Field(default=None, ge=1000, le=10_000_000_000)


class AiSettingsOut(OutModel):
    enabled: bool
    allow_documents: bool
    max_classification: str
    monthly_token_limit: int | None
    authorized_by_name: str | None
    authorized_at: datetime | None
    provider: str
    model: str
    month_tokens: int


class UsageRowOut(OutModel):
    user_id: str
    full_name: str | None
    requests: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
