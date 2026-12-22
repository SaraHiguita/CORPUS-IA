from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import OutModel, StrictModel

Classification = Literal["publico", "interno", "confidencial", "restringido"]
Visibility = Literal["organization", "department", "private"]


class DocumentOut(OutModel):
    id: str
    title: str
    original_filename: str
    file_type: str
    size_bytes: int
    classification: str
    visibility: str
    department_id: str | None
    department: str | None
    status: str
    page_count: int | None
    chunk_count: int
    uploaded_by: str
    uploaded_by_name: str | None
    created_at: datetime
    can_edit: bool


class DocumentUpdateIn(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    classification: Classification | None = None
    visibility: Visibility | None = None
    department_id: str | None = Field(default=None, max_length=36)


class SearchHitOut(OutModel):
    document_id: str
    title: str
    page: int | None
    excerpt: str
    classification: str
