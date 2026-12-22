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
    "ai:use": "Conversar con el asistente de IA",
    "ai:configure": "Autorizar y configurar el uso del proveedor de IA",
    "documents:upload": "Subir documentos y gestionar los propios",
    "documents:manage": "Ver y gestionar todos los documentos de la organización",
    "analytics:use": "Consultar datos, indicadores e informes a los que tiene acceso",
    "datasets:upload": "Subir conjuntos de datos y gestionar los propios",
    "datasets:manage": "Ver y gestionar todos los conjuntos de datos de la organización",
    "agents:use": "Encargar tareas a los agentes y aprobar sus acciones",
    "agents:manage": "Configurar los agentes y ver la actividad de agentes de la organización",
    "meetings:use": "Crear reuniones propias y trabajar en las reuniones compartidas con usted",
    "meetings:manage": "Configurar la conservación de reuniones y ver sus metadatos (nunca su contenido)",
    "integrations:manage": "Configurar las integraciones con Teams, Google Meet y Zoom de la organización",
    "privacy:manage": "Atender las solicitudes de privacidad (consultas, correcciones y eliminaciones) de las personas",
}

# Every system role can use the assistant, analytics, agents and meetings, and upload its own
# documents and datasets.
_BASE = ["ai:use", "documents:upload", "analytics:use", "datasets:upload", "agents:use", "meetings:use"]

SYSTEM_ROLES: dict[str, dict] = {
    "owner": {
        "name": "Propietario",
        "description": "Control total de la organización.",
        "permissions": list(PERMISSIONS),
    },
    "admin": {
        "name": "Administrador",
        "description": "Gestiona usuarios, departamentos, documentos y consulta auditoría.",
        "permissions": ["users:read", "users:manage", "roles:read", "departments:manage",
                        "audit:read", "security:read", "documents:manage", "datasets:manage", "agents:manage",
                        "meetings:manage", "integrations:manage", "privacy:manage", *_BASE],
    },
    "security_officer": {
        "name": "Oficial de seguridad",
        "description": "Supervisa la seguridad y responde a incidentes.",
        "permissions": ["users:read", "roles:read", "audit:read", "security:read", "security:manage", *_BASE],
    },
    "member": {
        "name": "Miembro",
        "description": "Usa el asistente y consulta los documentos a los que tiene acceso.",
        "permissions": [*_BASE],
    },
}
