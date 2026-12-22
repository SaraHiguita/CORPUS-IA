# Registro del proyecto — CORPUS AI

Registro vivo de lo implementado, lo pendiente, las pruebas y sus resultados, los riesgos, las decisiones, los incidentes y las limitaciones. Se actualiza al cerrar cada fase. Complementa a [ARQUITECTURA.md](ARQUITECTURA.md).

---

## Fase 1: Fundación segura (estado: implementada y verificada)

### Implementado

| Área | Qué hay | Dónde |
|---|---|---|
| Entorno | MySQL 8.4.9 local, sin servicio ni privilegios de administrador; escucha solo en 127.0.0.1; TLS obligatorio (TLS 1.3 verificado); `local_infile=OFF`; utf8mb4 | `scripts/setup-mysql.ps1` |
| Cuentas de BD | `corpus_migrator` (DDL), `corpus_app` (DML), `corpus_reader` (solo lectura). La aplicación nunca usa `root`. Todas exigen SSL | `scripts/setup-mysql.ps1` |
| Secretos | `.env` generado con secretos aleatorios y ACL de solo propietario. Credenciales fuera del repositorio, en `%LOCALAPPDATA%\CorpusAI\secrets` | `scripts/init-env.ps1`, `.gitignore` |
| Esquema | SQLAlchemy 2.0 + Alembic. `audit_logs` y `security_events` son de solo inserción, forzado por triggers en MySQL | `backend/alembic/versions/0001_identity_foundation.py` |
| Autenticación | Argon2id; política de contraseñas; bloqueo progresivo; límite por IP; JWT de 10 min revalidado contra la BD en cada petición; refresh opaco rotado en cada uso con detección de reutilización | `backend/app/services/auth.py`, `core/security.py` |
| Sesiones | Cookies HttpOnly, Secure y SameSite=Strict. Ningún token en localStorage. CSRF de doble envío. Listado y cierre de sesiones | `backend/app/api/deps.py`, `core/middleware.py` |
| MFA | TOTP con protección contra repetición; 10 códigos de recuperación de un solo uso (hash); secreto cifrado con AES-256-GCM y llavero rotable | `backend/app/services/mfa.py`, `core/crypto.py` |
| Multiempresa | La organización sale siempre de la sesión, nunca del cliente. Los recursos de otra organización responden 404 | `backend/app/repositories/identity.py` |
| RBAC | 4 roles de sistema y 8 permisos `recurso:acción` | `backend/app/core/permissions.py` |
| Anti-escalada | No se concede un rol con más permisos que los propios; solo un propietario gestiona propietarios; nadie cambia sus propios roles o estado; siempre queda un propietario; **no se actúa sobre alguien con más privilegios** | `backend/app/services/organizations.py` |
| Auditoría | Cadena de hashes; datos sensibles eliminados de los detalles; las denegaciones también se registran | `backend/app/services/audit.py` |
| API | Errores uniformes sin trazas internas; cabeceras de seguridad; límite de cuerpo de 1 MiB; límite global por IP; `/api/docs` solo en desarrollo | `backend/app/main.py`, `core/errors.py` |
| Interfaz | Diseño Pulso, claro y oscuro, adaptable. Inicio de sesión, MFA (TOTP o código de recuperación), cambio obligatorio de contraseña, Hoy, Mi cuenta (perfil, contraseña, MFA con QR generado en el navegador, sesiones, actividad) y Administración (usuarios, roles, departamentos, auditoría, eventos de seguridad). Todo con datos reales de la API. CSP estricta en producción | `frontend/src/` |
| Operación | Scripts de PowerShell: `check-deps`, `setup-*`, `migrate`, `start-*`, `stop-*`, `test`, `create-admin` | `scripts/` |

### Pruebas ejecutadas y resultados (21-12-2026)

| Prueba | Resultado |
|---|---|
| `pytest` completo (unitarias, integración y seguridad, BD `corpus_ai_test`) | **43/43 correctas** (56 s) |
| Prueba de mutación: se quitó el filtro de organización en `get_membership` | La prueba de aislamiento **falló como se esperaba** (1 fallida); al restaurarlo, 10/10 |
| E2E a través del proxy de Vite (como el navegador): CSRF, login, cambio obligatorio, MFA, administración, aislamiento entre organizaciones, anti-escalada, cierre de sesión, rotación de refresh | **36/36 correctas** |
| `bandit -r app` | Sin hallazgos (tras corregir un `assert`) |
| `pip-audit` | Sin vulnerabilidades conocidas |
| `npm audit` | 0 vulnerabilidades |
| `tsc -b && vite build`; `oxlint` | Compila; lint sin errores (6 avisos de fast refresh) |
| MySQL con `ssl-mode=DISABLED` | Rechazado (ERROR 3159) |

### Vulnerabilidades encontradas y corregidas

1. **Escalada horizontal entre administradores y propietarios** (detectada en la prueba E2E). `update_member` no comprobaba que el usuario modificado tuviera privilegios iguales o menores. Un administrador podía suspender a un propietario cuando había dos, o quitar roles a un oficial de seguridad. **Corrección:** regla común `_ensure_not_more_privileged`, aplicada a la edición y al restablecimiento de contraseña, con registro `users.manage_denied`. Prueba de regresión: `test_admin_cannot_act_on_more_privileged_members`.
2. **Suplantación de IP posible en el script de arranque.** `--proxy-headers` hacía que uvicorn confiara en `X-Forwarded-For`, que el proxy de Vite reenvía tal cual; un cliente podía falsear su IP y eludir el límite por IP. **Corrección:** se arranca con `--no-proxy-headers`.
3. **`assert` en código de producción** (bandit B101). Sustituido por una comprobación explícita.
4. **ACL vacía en `.env`** (`(OI)(CI)` aplicado a un archivo). Corregido en `Set-OwnerOnlyAcl` y reaplicado.

### Incidentes

- La migración inicial falló con el error 1419: crear triggers con binlog activo exige `log_bin_trust_function_creators`. Se activó en `my.ini` y se rehízo la base de datos (no contenía datos).

### Decisiones

| Decisión | Motivo |
|---|---|
| MySQL sin servicio de Windows, datos en `%LOCALAPPDATA%` | La sesión no tiene permisos de administrador; no se usa Docker ni máquinas virtuales |
| `log_bin_trust_function_creators=ON` | Necesario para crear los triggers de solo inserción sin conceder SUPER a la cuenta de migración |
| Certificado de MySQL autofirmado, `ssl_verify_identity=False` | La conexión es local. Se verifica la CA, pero no el nombre del host |
| Recuperación de contraseña por administrador, no por correo | No hay un SMTP configurado; no se simula un envío |
| QR del MFA generado en el navegador | El secreto no sale hacia servicios de terceros |
| Sin chat ni asistente en la interfaz de la fase 1 | No se muestran funciones que aún no existen |

### Riesgos pendientes

| Riesgo | Mitigación prevista |
|---|---|
| Limitador de intentos en memoria (se reinicia con el proceso y no se comparte entre procesos) | Persistirlo en MySQL antes de usar varios procesos |
| No hay copia de seguridad automatizada de MySQL | Script de copia cifrada en la fase de operación |
| `cookie_secure` exige HTTPS fuera de `localhost` | Configurar TLS (certificado de la organización) antes de exponer la aplicación en la red |
| Auditoría sin anclaje externo: un administrador de BD con `root` podría reescribir la cadena | Exportar periódicamente el hash de la cabeza de la cadena a un almacenamiento externo |
| Interfaz no revisada visualmente en un navegador por el equipo | Revisión manual en claro y oscuro y en móvil antes de cerrar la fase |

### Limitaciones conocidas

- Solo existen roles de sistema; los roles personalizados y ABAC llegarán en fases posteriores.
- No hay SSO (Entra ID / Google). No se declara ninguna integración externa como funcional.
- No se declara cumplimiento normativo: no se ha hecho una evaluación formal.
- El sistema no es invulnerable; lo anterior describe controles probados, no garantías.

### Pendiente para la fase 2

- Elegir el proveedor de LLM (o un modelo local) y su clave, con autorización explícita para enviarle datos.
- Chat con el asistente, historial cifrado y controles de inyección de instrucciones.
