from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import EmailStr, Field

from app.schemas.common import OutModel, StrictModel


class MemberCreateIn(StrictModel):
    email: EmailStr = Field(max_length=320)
    full_name: str = Field(min_length=2, max_length=200)
    role_keys: list[str] = Field(default_factory=lambda: ["member"], max_length=10)
    department_id: str | None = Field(default=None, max_length=36)


class MemberUpdateIn(StrictModel):
    status: Literal["active", "suspended"] | None = None
    role_keys: list[str] | None = Field(default=None, max_length=10)
    department_id: str | None = Field(default=None, max_length=36)


class MemberOut(OutModel):
    id: str
    user_id: str
    email: str
    full_name: str
    status: str
    roles: list[str]
    department_id: str | None
    department: str | None
    mfa_enabled: bool
    last_login_at: datetime | None
    locked: bool


class MemberCreatedOut(OutModel):
    member: MemberOut
    temporary_password: str | None


class TempPasswordOut(OutModel):
    temporary_password: str


class RoleOut(OutModel):
    key: str
    name: str
    description: str
    permissions: list[str]


class DepartmentIn(StrictModel):
    name: str = Field(min_length=2, max_length=120)


class DepartmentOut(OutModel):
    id: str
    name: str
    members: int | None = None


class OrgSettingsIn(StrictModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    default_classification: Literal["publico", "interno", "confidencial", "restringido"] | None = None
    privacy_contact: EmailStr | None = Field(default=None, max_length=320)


class OrgSettingsOut(OutModel):
    id: str
    name: str
    slug: str
    default_classification: str
    privacy_contact: str | None
    created_at: datetime


class AuditOut(OutModel):
    id: int
    created_at: datetime
    actor_type: str
    actor_user_id: str | None
    actor_name: str | None
    action: str
    resource_type: str | None
    resource_id: str | None
    outcome: str
    ip_address: str | None
    details: dict | None


class SecurityEventOut(OutModel):
    id: int
    created_at: datetime
    user_id: str | None
    event_type: str
    severity: str
    ip_address: str | None
    details: dict | None


class Page[T](OutModel):
    items: list[T]
    total: int
