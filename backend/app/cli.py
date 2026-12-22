"""Administrative commands.

    python -m app.cli bootstrap --org-name "Mi Empresa" --org-slug mi-empresa --email a@b.co --name "Nombre"
    python -m app.cli verify-audit
    python -m app.cli stt-download      # installs the local transcription model (phase 6)
    python -m app.cli apply-retention   # applies the meeting retention policies now

``bootstrap`` creates the first organization and its owner. The owner receives a
temporary password, shown once, and must change it at first login.
"""

from __future__ import annotations

import argparse
import sys

from app.core.security import generate_temporary_password, hash_password, utcnow
from app.db.session import get_sessionmaker
from app.models import Membership, User
from app.repositories import identity as repo
from app.services import audit, organizations
from app.services.audit import Actor


def bootstrap(org_name: str, org_slug: str, email: str, full_name: str) -> None:
    db = get_sessionmaker()()
    try:
        org = organizations.create_organization(db, org_name, org_slug)
        email = email.strip().lower()
        user = repo.get_user_by_email(db, email)
        temp = None
        if user is None:
            temp = generate_temporary_password()
            user = User(email=email, full_name=full_name.strip(), password_hash=hash_password(temp),
                        must_change_password=True, password_changed_at=utcnow())
            db.add(user)
            db.flush()
        owner = repo.get_roles_by_keys(db, org.id, ["owner"])
        db.add(Membership(organization_id=org.id, user_id=user.id, roles=owner))
        db.commit()
        audit.record("org.bootstrap", "success", Actor(actor_type="system", org_id=org.id),
                     resource_type="organization", resource_id=org.id, details={"owner_user_id": user.id})
        print(f"Organizacion creada: {org.name} ({org.slug})")
        print(f"Propietario: {user.email}")
        if temp:
            print("Contrasena temporal (se muestra una sola vez; debe cambiarse al iniciar sesion):")
            print(f"  {temp}")
        else:
            print("El usuario ya existia: conserva su contrasena actual.")
    finally:
        db.close()


def sync_roles() -> None:
    from sqlalchemy import select

    from app.models import Organization
    db = get_sessionmaker()()
    try:
        for org in db.scalars(select(Organization)):
            organizations.sync_system_roles(db, org)
        db.commit()
        print("Roles del sistema sincronizados.")
    finally:
        db.close()


def verify_audit() -> int:
    db = get_sessionmaker()()
    try:
        ok, broken = audit.verify_audit_chain(db)
    finally:
        db.close()
    print("Cadena de auditoria integra." if ok else f"Cadena de auditoria ALTERADA desde el registro {broken}.")
    return 0 if ok else 2


def stt_download() -> int:
    """Installs the local speech-to-text model (only command that downloads anything)."""
    from app.meetings import stt
    root = stt.download_model()
    ok = stt.WhisperEngine().available()
    print(f"Modelo de transcripcion instalado en: {root}" if ok else "No se pudo instalar el modelo.")
    return 0 if ok else 1


def apply_retention() -> int:
    from app.services import meetings
    db = get_sessionmaker()()
    try:
        totals = meetings.apply_retention(db)
    finally:
        db.close()
    print("Retencion aplicada: " + ", ".join(f"{k}={v}" for k, v in totals.items()))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="corpus")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bootstrap")
    b.add_argument("--org-name", required=True)
    b.add_argument("--org-slug", required=True)
    b.add_argument("--email", required=True)
    b.add_argument("--name", required=True)
    sub.add_parser("sync-roles")
    sub.add_parser("verify-audit")
    sub.add_parser("stt-download")
    sub.add_parser("apply-retention")
    a = p.parse_args(argv)
    if a.cmd == "bootstrap":
        bootstrap(a.org_name, a.org_slug, a.email, a.name)
    elif a.cmd == "sync-roles":
        sync_roles()
    elif a.cmd == "verify-audit":
        return verify_audit()
    elif a.cmd == "stt-download":
        return stt_download()
    elif a.cmd == "apply-retention":
        return apply_retention()
    return 0


if __name__ == "__main__":
    sys.exit(main())
