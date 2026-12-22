"""Data access for identity entities.

Rule: every function that reads tenant data takes ``org_id`` and filters by it.
There is intentionally no "get membership by id" without an organization.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Department, Membership, Organization, Permission, Role, User


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def get_user(db: Session, user_id: str) -> User | None:
    return db.get(User, user_id)


def get_org(db: Session, org_id: str) -> Organization | None:
    return db.get(Organization, org_id)


def get_org_by_slug(db: Session, slug: str) -> Organization | None:
    return db.scalar(select(Organization).where(Organization.slug == slug))


def get_membership(db: Session, org_id: str, membership_id: str) -> Membership | None:
    return db.scalar(select(Membership).where(Membership.organization_id == org_id,
                                              Membership.id == membership_id))


def get_membership_for_user(db: Session, org_id: str, user_id: str) -> Membership | None:
    return db.scalar(select(Membership).where(Membership.organization_id == org_id,
                                              Membership.user_id == user_id))


def first_active_membership(db: Session, user_id: str) -> Membership | None:
    return db.scalar(
        select(Membership)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(Membership.user_id == user_id, Membership.status == "active", Organization.status == "active")
        .order_by(Membership.created_at)
        .limit(1)
    )


def list_memberships(db: Session, org_id: str, limit: int = 200, offset: int = 0) -> list[Membership]:
    return list(db.scalars(
        select(Membership).join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == org_id)
        .order_by(User.full_name).limit(limit).offset(offset)
    ))


def count_active_owners(db: Session, org_id: str) -> int:
    from app.models import membership_roles
    return db.scalar(
        select(func.count(func.distinct(Membership.id)))
        .join(membership_roles, membership_roles.c.membership_id == Membership.id)
        .join(Role, Role.id == membership_roles.c.role_id)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == org_id, Membership.status == "active",
               User.is_active.is_(True), Role.key == "owner", Role.organization_id == org_id)
    ) or 0


def list_roles(db: Session, org_id: str) -> list[Role]:
    return list(db.scalars(select(Role).where(Role.organization_id == org_id).order_by(Role.name)))


def get_roles_by_keys(db: Session, org_id: str, keys: list[str]) -> list[Role]:
    if not keys:
        return []
    return list(db.scalars(select(Role).where(Role.organization_id == org_id, Role.key.in_(keys))))


def list_departments(db: Session, org_id: str) -> list[Department]:
    return list(db.scalars(select(Department).where(Department.organization_id == org_id)
                           .order_by(Department.name)))


def get_department(db: Session, org_id: str, department_id: str) -> Department | None:
    return db.scalar(select(Department).where(Department.organization_id == org_id,
                                              Department.id == department_id))


def all_permissions(db: Session) -> list[Permission]:
    return list(db.scalars(select(Permission)))


def permission_keys(membership: Membership) -> set[str]:
    return {p.key for r in membership.roles for p in r.permissions}
