"""Permission catalog and system roles. Permissions are ``resource:action`` strings.
New modules add their permissions here and in a migration/seed."""

from __future__ import annotations

PERMISSIONS: dict[str, str] = {
    "org:manage": "Administrar la configuración de la organización",
    "users:read": "Ver usuarios y sus roles",
    "users:manage": "Crear, suspender y cambiar roles de usuarios",
    "roles:read": "Ver roles y permisos",
    "departments:manage": "Crear y editar departamentos",
    "audit:read": "Consultar el registro de auditoría de la organización",
    "security:read": "Ver eventos de seguridad",
    "security:manage": "Revocar sesiones de otros usuarios y gestionar incidentes",
}

SYSTEM_ROLES: dict[str, dict] = {
    "owner": {
        "name": "Propietario",
        "description": "Control total de la organización.",
        "permissions": list(PERMISSIONS),
    },
    "admin": {
        "name": "Administrador",
        "description": "Gestiona usuarios, departamentos y consulta auditoría.",
        "permissions": ["users:read", "users:manage", "roles:read", "departments:manage",
                        "audit:read", "security:read"],
    },
    "security_officer": {
        "name": "Oficial de seguridad",
        "description": "Supervisa la seguridad y responde a incidentes.",
        "permissions": ["users:read", "roles:read", "audit:read", "security:read", "security:manage"],
    },
    "member": {
        "name": "Miembro",
        "description": "Usuario de la plataforma. Los permisos de cada módulo se añaden en su fase.",
        "permissions": [],
    },
}
