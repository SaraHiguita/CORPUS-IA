"""Organizations, members, roles and departments, with anti-escalation rules."""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, forbidden, not_found
from app.core.permissions import PERMISSIONS, SYSTEM_ROLES
from app.core.security import generate_temporary_password, hash_password, utcnow
from app.models import Department, Document, Membership, Organization, Permission, Role, User
from app.repositories import identity as repo
from app.services import audit, auth
from app.services.audit import Actor

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,78}[a-z0-9])$")


@dataclass(frozen=True)
class ActorCtx:
    """The minimum the service needs about who is acting (built from the authenticated context)."""
    user_id: str
    org_id: str
    membership_id: str
    permissions: frozenset[str]
    role_keys: frozenset[str]
    ip: str | None

    def actor(self) -> Actor:
        return Actor(user_id=self.user_id, org_id=self.org_id, ip=self.ip)


def ensure_permission_catalog(db: Session) -> dict[str, Permission]:
    existing = {p.key: p for p in repo.all_permissions(db)}
    for key, desc in PERMISSIONS.items():
        if key not in existing:
            p = Permission(key=key, description=desc)
            db.add(p)
            existing[key] = p
        elif existing[key].description != desc:
            existing[key].description = desc
    db.flush()
    return existing


def sync_system_roles(db: Session, org: Organization) -> None:
    perms = ensure_permission_catalog(db)
    current = {r.key: r for r in repo.list_roles(db, org.id)}
    for key, spec in SYSTEM_ROLES.items():
        role = current.get(key)
        if role is None:
            role = Role(organization_id=org.id, key=key, name=spec["name"], description=spec["description"],
                        is_system=True)
            db.add(role)
        role.permissions = [perms[k] for k in spec["permissions"]]
    db.flush()


def create_organization(db: Session, name: str, slug: str) -> Organization:
    if not SLUG_RE.match(slug):
        raise AppError(400, "invalid_slug", "El identificador solo admite minúsculas, números y guiones.")
    if repo.get_org_by_slug(db, slug):
        raise AppError(409, "org_exists", "Ya existe una organización con ese identificador.")
    org = Organization(name=name.strip(), slug=slug)
    db.add(org)
    db.flush()
    sync_system_roles(db, org)
    return org


def _check_role_grant(ctx: ActorCtx, roles: list[Role]) -> None:
    for role in roles:
        if role.key == "owner" and "owner" not in ctx.role_keys:
            raise forbidden("Solo un propietario puede asignar el rol de propietario.")
        missing = {p.key for p in role.permissions} - ctx.permissions
        if missing:
            raise forbidden("No puede asignar un rol con permisos que usted no tiene.")


def _resolve_roles(db: Session, org_id: str, keys: list[str]) -> list[Role]:
    keys = sorted(set(keys))
    roles = repo.get_roles_by_keys(db, org_id, keys)
    if len(roles) != len(keys):
        raise AppError(400, "invalid_role", "Uno o más roles no existen en esta organización.")
    return roles


def _resolve_department(db: Session, org_id: str, department_id: str | None) -> Department | None:
    if department_id is None:
        return None
    dep = repo.get_department(db, org_id, department_id)
    if dep is None:
        raise AppError(400, "invalid_department", "El departamento no existe en esta organización.")
    return dep


def add_member(db: Session, ctx: ActorCtx, email: str, full_name: str, role_keys: list[str],
               department_id: str | None) -> tuple[Membership, str | None]:
    """Returns the membership and, for brand-new users, a one-time temporary password."""
    email = email.strip().lower()
    roles = _resolve_roles(db, ctx.org_id, role_keys or ["member"])
    _check_role_grant(ctx, roles)
    dep = _resolve_department(db, ctx.org_id, department_id)

    temp_password: str | None = None
    user = repo.get_user_by_email(db, email)
    if user is None:
        temp_password = generate_temporary_password()
        user = User(email=email, full_name=full_name.strip(), password_hash=hash_password(temp_password),
                    must_change_password=True, password_changed_at=utcnow())
        db.add(user)
        db.flush()
    elif repo.get_membership_for_user(db, ctx.org_id, user.id):
        raise AppError(409, "member_exists", "Esa persona ya pertenece a la organización.")

    membership = Membership(organization_id=ctx.org_id, user_id=user.id,
                            department_id=dep.id if dep else None, roles=roles)
    db.add(membership)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "member_exists", "Esa persona ya pertenece a la organización.") from None
    audit.record("users.add", "success", ctx.actor(), resource_type="membership", resource_id=membership.id,
                 details={"roles": [r.key for r in roles], "new_account": temp_password is not None})
    return membership, temp_password


def update_member(db: Session, ctx: ActorCtx, membership_id: str, *, status: str | None,
                  role_keys: list[str] | None, department_id: str | None, set_department: bool) -> Membership:
    m = repo.get_membership(db, ctx.org_id, membership_id)
    if m is None:
        raise not_found("Usuario")
    if m.id == ctx.membership_id and (status is not None or role_keys is not None):
        raise forbidden("No puede cambiar sus propios roles ni su estado.")
    if m.id != ctx.membership_id:
        _ensure_not_more_privileged(ctx, m, "No puede modificar a alguien con más privilegios que usted.")
    changes: dict = {}
    if role_keys is not None:
        new_roles = _resolve_roles(db, ctx.org_id, role_keys)
        current = {r.key for r in m.roles}
        # Granting or revoking an owner both require being owner
        if ("owner" in current) != ("owner" in {r.key for r in new_roles}) and "owner" not in ctx.role_keys:
            raise forbidden("Solo un propietario puede cambiar el rol de propietario.")
        _check_role_grant(ctx, [r for r in new_roles if r.key not in current])
        m.roles = new_roles
        changes["roles"] = sorted(r.key for r in new_roles)
    if status is not None:
        m.status = status
        changes["status"] = status
    if set_department:
        dep = _resolve_department(db, ctx.org_id, department_id)
        m.department_id = dep.id if dep else None
        changes["department_id"] = m.department_id
    db.flush()
    if repo.count_active_owners(db, ctx.org_id) < 1:
        db.rollback()
        raise AppError(409, "last_owner", "La organización debe conservar al menos un propietario activo.")
    db.commit()
    if status == "suspended":
        _revoke_org_sessions(db, m)
    audit.record("users.update", "success", ctx.actor(), resource_type="membership", resource_id=m.id,
                 details=changes)
    return m


def _ensure_not_more_privileged(ctx: ActorCtx, m: Membership, message: str) -> None:
    """An actor may only act on members whose permissions are a subset of their own; owners only by owners."""
    if not repo.permission_keys(m) <= ctx.permissions or (
            "owner" in {r.key for r in m.roles} and "owner" not in ctx.role_keys):
        audit.record("users.manage_denied", "denied", ctx.actor(), resource_type="membership", resource_id=m.id)
        raise forbidden(message)


def _revoke_org_sessions(db: Session, m: Membership) -> None:
    from app.models import UserSession
    for s in db.scalars(select(UserSession).where(UserSession.user_id == m.user_id,
                                                  UserSession.organization_id == m.organization_id,
                                                  UserSession.revoked_at.is_(None))):
        s.revoked_at, s.revoked_reason = utcnow(), "membership_suspended"
    db.commit()


def reset_member_password(db: Session, ctx: ActorCtx, membership_id: str) -> str:
    m = repo.get_membership(db, ctx.org_id, membership_id)
    if m is None:
        raise not_found("Usuario")
    if m.id == ctx.membership_id:
        raise forbidden("Use la opción de cambio de contraseña de su perfil.")
    _ensure_not_more_privileged(ctx, m, "No puede restablecer la contraseña de alguien con más privilegios que usted.")
    temp = generate_temporary_password()
    m.user.password_hash = hash_password(temp)
    m.user.must_change_password = True
    m.user.failed_login_count = 0
    m.user.locked_until = None
    db.commit()
    auth.revoke_user_sessions(db, m.user_id, "admin_password_reset")
    audit.record("users.password_reset", "success", ctx.actor(), resource_type="membership", resource_id=m.id)
    audit.security_event("admin_password_reset", "medium", org_id=ctx.org_id, user_id=m.user_id, ip=ctx.ip,
                         details={"by": ctx.user_id})
    return temp


def create_department(db: Session, ctx: ActorCtx, name: str) -> Department:
    dep = Department(organization_id=ctx.org_id, name=name.strip())
    db.add(dep)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "department_exists", "Ya existe un departamento con ese nombre.") from None
    audit.record("departments.create", "success", ctx.actor(), resource_type="department", resource_id=dep.id)
    return dep


def rename_department(db: Session, ctx: ActorCtx, dep_id: str, name: str) -> Department:
    dep = db.scalar(select(Department).where(Department.id == dep_id, Department.organization_id == ctx.org_id))
    if dep is None:
        raise not_found("Departamento")
    dep.name = name.strip()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "department_exists", "Ya existe un departamento con ese nombre.") from None
    audit.record("departments.update", "success", ctx.actor(), resource_type="department", resource_id=dep.id)
    return dep


def delete_department(db: Session, ctx: ActorCtx, dep_id: str) -> None:
    """Only an empty department can be deleted: members and department-visible documents would
    otherwise change audience silently."""
    dep = db.scalar(select(Department).where(Department.id == dep_id, Department.organization_id == ctx.org_id))
    if dep is None:
        raise not_found("Departamento")
    members = db.scalar(select(func.count()).select_from(Membership).where(Membership.department_id == dep.id))
    docs = db.scalar(select(func.count()).select_from(Document).where(Document.department_id == dep.id))
    if members or docs:
        raise AppError(409, "department_in_use", f"El departamento tiene {members} persona(s) y {docs} documento(s). "
                                                 "Reasígnelos antes de eliminarlo.")
    db.delete(dep)
    db.commit()
    audit.record("departments.delete", "success", ctx.actor(), resource_type="department", resource_id=dep_id)


def update_settings(db: Session, ctx: ActorCtx, fields: dict) -> Organization:
    org = get_org_or_404(db, ctx.org_id)
    changed = []
    if fields.get("name"):
        org.name = " ".join(fields["name"].split())[:200]
        changed.append("name")
    if fields.get("default_classification"):
        org.default_classification = fields["default_classification"]
        changed.append("default_classification")
    if "privacy_contact" in fields:
        org.privacy_contact = (fields["privacy_contact"] or None)
        changed.append("privacy_contact")
    db.commit()
    audit.record("org.settings", "success", ctx.actor(), resource_type="organization", resource_id=org.id,
                 details={"fields": changed})
    return org


def get_org_or_404(db: Session, org_id: str) -> Organization:
    org = db.scalar(select(Organization).where(Organization.id == org_id))
    if org is None:
        raise not_found("Organización")
    return org
