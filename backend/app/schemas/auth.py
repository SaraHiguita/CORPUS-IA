from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import EmailStr, Field

from app.schemas.common import OutModel, StrictModel


class LoginIn(StrictModel):
    email: EmailStr = Field(max_length=320)
    password: str = Field(min_length=1, max_length=256)


class LoginOut(OutModel):
    status: Literal["ok", "mfa_required"]


class RegisterIn(StrictModel):
    org_name: str = Field(min_length=2, max_length=200)
    org_slug: str = Field(min_length=3, max_length=80)
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr = Field(max_length=320)
    password: str = Field(min_length=1, max_length=128)


class MfaCodeIn(StrictModel):
    code: str = Field(min_length=6, max_length=16)


class PasswordChangeIn(StrictModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class MfaDisableIn(StrictModel):
    password: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=6, max_length=16)


class MfaSetupOut(OutModel):
    secret: str
    otpauth_uri: str


class RecoveryCodesOut(OutModel):
    recovery_codes: list[str]


class OrgOut(OutModel):
    id: str
    name: str
    slug: str
    default_classification: str = "interno"
    privacy_contact: str | None = None


class MeOut(OutModel):
    id: str
    email: str
    full_name: str
    organization: OrgOut
    roles: list[str]
    permissions: list[str]
    department: str | None
    mfa_enabled: bool
    recovery_codes_left: int
    must_change_password: bool
    password_changed_at: datetime | None
    last_login_at: datetime | None


class SessionOut(OutModel):
    id: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    ip_address: str | None
    user_agent: str | None
    mfa_verified: bool
    current: bool


class ActivityOut(OutModel):
    id: int
    created_at: datetime
    action: str
    outcome: str
    ip_address: str | None
    resource_type: str | None
