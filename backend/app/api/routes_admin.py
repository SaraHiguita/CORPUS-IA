"""Organization administration. Every query is scoped to ctx.org.id (from the session)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, require
from app.core.errors import not_found
from app.core.security import utcnow
from app.db.session import get_db
from app.models import AuditLog, Membership, SecurityEvent, User, UserSession
from app.repositories import identity as repo
from app.schemas.admin import (AuditOut, DepartmentIn, DepartmentOut, MemberCreatedOut, MemberCreateIn,
                               MemberOut, MemberUpdateIn, OrgSettingsIn, OrgSettingsOut, Page, RoleOut,
                               SecurityEventOut, TempPasswordOut)
from app.schemas.common import Message
from app.services import audit, organizations

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _member_out(m: Membership) -> MemberOut:
    now = utcnow()
    return MemberOut(
        id=m.id, user_id=m.user_id, email=m.user.email, full_name=m.user.full_name, status=m.status,
        roles=sorted(r.key for r in m.roles), department_id=m.department_id,
        department=m.department.name if m.department else None, mfa_enabled=m.user.mfa_enabled,
        last_login_at=m.user.last_login_at, locked=bool(m.user.locked_until and m.user.locked_until > now),
    )


@router.get("/users", response_model=list[MemberOut])
def list_users(ctx: AuthContext = Depends(require("users:read")), db: Session = Depends(get_db)):
    return [_member_out(m) for m in repo.list_memberships(db, ctx.org.id)]


@router.post("/users", response_model=MemberCreatedOut, status_code=201)
def add_user(body: MemberCreateIn, ctx: AuthContext = Depends(require("users:manage")),
             db: Session = Depends(get_db)):
    m, temp = organizations.add_member(db, ctx.actor_ctx(), body.email, body.full_name, body.role_keys,
                                       body.department_id)
    return MemberCreatedOut(member=_member_out(m), temporary_password=temp)


@router.get("/users/{membership_id}", response_model=MemberOut)
def get_user(membership_id: str, ctx: AuthContext = Depends(require("users:read")), db: Session = Depends(get_db)):
    m = repo.get_membership(db, ctx.org.id, membership_id)
    if m is None:
        raise not_found("Usuario")
    return _member_out(m)


@router.patch("/users/{membership_id}", response_model=MemberOut)
def update_user(membership_id: str, body: MemberUpdateIn, ctx: AuthContext = Depends(require("users:manage")),
                db: Session = Depends(get_db)):
    m = organizations.update_member(
        db, ctx.actor_ctx(), membership_id, status=body.status, role_keys=body.role_keys,
        department_id=body.department_id, set_department="department_id" in body.model_fields_set,
    )
    return _member_out(m)


@router.post("/users/{membership_id}/reset-password", response_model=TempPasswordOut)
def reset_password(membership_id: str, ctx: AuthContext = Depends(require("users:manage")),
                   db: Session = Depends(get_db)):
    return TempPasswordOut(temporary_password=organizations.reset_member_password(db, ctx.actor_ctx(), membership_id))


@router.post("/users/{membership_id}/revoke-sessions", response_model=Message)
def revoke_user_sessions(membership_id: str, ctx: AuthContext = Depends(require("security:manage")),
                         db: Session = Depends(get_db)):
    m = repo.get_membership(db, ctx.org.id, membership_id)
    if m is None:
        raise not_found("Usuario")
    n = 0
    for s in db.scalars(select(UserSession).where(UserSession.user_id == m.user_id,
                                                  UserSession.organization_id == ctx.org.id,
                                                  UserSession.revoked_at.is_(None))):
        s.revoked_at, s.revoked_reason = utcnow(), "admin_revoked"
        n += 1
    db.commit()
    audit.record("sessions.admin_revoke", "success", ctx.actor(), resource_type="membership", resource_id=m.id,
                 details={"count": n})
    return Message(message=f"Se cerraron {n} sesiones.")


@router.get("/roles", response_model=list[RoleOut])
def roles(ctx: AuthContext = Depends(require("roles:read")), db: Session = Depends(get_db)):
    return [RoleOut(key=r.key, name=r.name, description=r.description,
                    permissions=sorted(p.key for p in r.permissions)) for r in repo.list_roles(db, ctx.org.id)]


@router.get("/departments", response_model=list[DepartmentOut])
def departments(ctx: AuthContext = Depends(require("users:read")), db: Session = Depends(get_db)):
    counts = dict(db.execute(select(Membership.department_id, func.count())
                             .where(Membership.organization_id == ctx.org.id, Membership.department_id.is_not(None))
                             .group_by(Membership.department_id)).all())
    return [DepartmentOut(id=d.id, name=d.name, members=counts.get(d.id, 0))
            for d in repo.list_departments(db, ctx.org.id)]


@router.patch("/departments/{dep_id}", response_model=DepartmentOut)
def rename_department(dep_id: str, body: DepartmentIn, ctx: AuthContext = Depends(require("departments:manage")),
                      db: Session = Depends(get_db)):
    d = organizations.rename_department(db, ctx.actor_ctx(), dep_id, body.name)
    return DepartmentOut(id=d.id, name=d.name)


@router.delete("/departments/{dep_id}", response_model=Message)
def delete_department(dep_id: str, ctx: AuthContext = Depends(require("departments:manage")),
                      db: Session = Depends(get_db)):
    organizations.delete_department(db, ctx.actor_ctx(), dep_id)
    return Message()


# ---------------------------------------------------------------- organization settings (phase 9)

def _org_out(org) -> OrgSettingsOut:
    return OrgSettingsOut(id=org.id, name=org.name, slug=org.slug, default_classification=org.default_classification,
                          privacy_contact=org.privacy_contact, created_at=org.created_at)


@router.get("/organization", response_model=OrgSettingsOut)
def get_organization(ctx: AuthContext = Depends(require("org:manage")), db: Session = Depends(get_db)):
    return _org_out(organizations.get_org_or_404(db, ctx.org.id))


@router.patch("/organization", response_model=OrgSettingsOut)
def update_organization(body: OrgSettingsIn, ctx: AuthContext = Depends(require("org:manage")),
                        db: Session = Depends(get_db)):
    fields = {k: getattr(body, k) for k in body.model_fields_set}
    return _org_out(organizations.update_settings(db, ctx.actor_ctx(), fields))


@router.post("/departments", response_model=DepartmentOut, status_code=201)
def create_department(body: DepartmentIn, ctx: AuthContext = Depends(require("departments:manage")),
                      db: Session = Depends(get_db)):
    d = organizations.create_department(db, ctx.actor_ctx(), body.name)
    return DepartmentOut(id=d.id, name=d.name)


@router.get("/audit", response_model=Page[AuditOut])
def audit_log(ctx: AuthContext = Depends(require("audit:read")), db: Session = Depends(get_db),
              limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=100_000),
              action: str | None = Query(None, max_length=80)):
    base = select(AuditLog).where(AuditLog.organization_id == ctx.org.id)
    if action:
        base = base.where(AuditLog.action == action)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = list(db.scalars(base.order_by(AuditLog.id.desc()).limit(limit).offset(offset)))
    ids = {r.actor_user_id for r in rows if r.actor_user_id}
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).all()) if ids else {}
    return Page[AuditOut](items=[AuditOut(**{c: getattr(r, c) for c in (
        "id", "created_at", "actor_type", "actor_user_id", "action", "resource_type", "resource_id",
        "outcome", "ip_address", "details")}, actor_name=names.get(r.actor_user_id)) for r in rows], total=total)


@router.get("/security-events", response_model=Page[SecurityEventOut])
def security_events(ctx: AuthContext = Depends(require("security:read")), db: Session = Depends(get_db),
                    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=100_000)):
    base = select(SecurityEvent).where(SecurityEvent.organization_id == ctx.org.id)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(base.order_by(SecurityEvent.id.desc()).limit(limit).offset(offset))
    return Page[SecurityEventOut](items=[SecurityEventOut.model_validate(r) for r in rows], total=total)
