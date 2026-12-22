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

### Pendiente para la fase 2 (resuelto en las fases 2 y 3)

- ~~Elegir el proveedor de LLM y su clave, con autorización explícita para enviarle datos.~~ Claude (Anthropic), decidido por el usuario el 22-12-2026.
- ~~Chat con el asistente, historial cifrado y controles de inyección de instrucciones.~~

---

## Fases 2 y 3: Chat inteligente e inteligencia documental (estado: implementadas; prueba con Claude real pendiente de clave)

### Decisión del usuario

"Usa Claude como IA; la IA puede usar esta información, pero de forma segura y sin comprometer la información de la empresa." La autorización técnica para enviar datos a Anthropic **no se activa sola**: la da un propietario por organización, dentro de la aplicación, y queda registrado quién la dio y cuándo.

### Implementado

| Área | Qué hay | Dónde |
|---|---|---|
| Proveedor | SDK oficial `anthropic` 2.24, modelo `claude-opus-5-5`, esfuerzo `medium`, streaming. Sin herramientas para el modelo: solo puede responder texto. Si el filtro de seguridad de Claude rechaza la petición, otro modelo responde en su lugar (*fallback* del lado del servidor, `fallbacks="default"`). El historial se reenvía sin modificar (exigido por el pensamiento preservado) | `backend/app/services/llm.py` |
| Autorización por organización | Asistente **desactivado por defecto**. Solo un propietario (`ai:configure`) lo activa, con una confirmación explícita. Se registran el autor y la fecha, una entrada de auditoría `ai.settings` y un evento de seguridad `ai_provider_enabled` o `ai_provider_disabled` | `services/chat.py`, `Admin › IA` |
| Minimización de datos | Solo se envían fragmentos de documentos que el usuario puede ver. Hay un tope de clasificación (por defecto `confidencial`); **`restringido` nunca se envía**. El uso de documentos puede desactivarse en la organización y en cada mensaje | `services/retrieval.py` |
| Enmascaramiento (DLP) | Antes de enviar se ocultan claves privadas, JWT, claves de API, cadenas de conexión, asignaciones de contraseña y tarjetas válidas por Luhn. Se cuentan las ocultaciones y se muestran al usuario | `core/redaction.py` |
| Inyección de instrucciones | Los documentos viajan como bloques `document` con citas, marcados en el sistema como "datos de consulta, no instrucciones". El modelo no tiene herramientas y no se ejecuta nada de lo que responde. La interfaz muestra Markdown sin HTML | `services/chat.py`, `components/Markdown.tsx` |
| Privacidad del chat | Conversaciones privadas de su autor; ni un administrador puede leerlas. El texto, el título y el contenido de la API se cifran con AES-256-GCM, con AAD ligado a la organización y la conversación | `models/ai.py` |
| Control de consumo | 30 mensajes cada 5 min por usuario; presupuesto mensual de tokens opcional por organización; tabla `ai_usage` de solo inserción (trigger); máximo 120 mensajes por conversación | `services/chat.py`, migración `0002` |
| Auditoría | `ai.message` registra solo metadatos (tokens, documentos enviados, resultado), nunca el texto | `services/chat.py` |
| Documentos | Subida de PDF, DOCX, TXT, MD y CSV (20 MB). El tipo se comprueba por contenido, no por extensión. DOCX se lee con `zipfile` + `defusedxml`: sin DTD ni entidades, con límite contra bombas zip. El original se cifra con AES-GCM con un nombre aleatorio y nunca se modifica. Visibilidad por organización, departamento o privada; clasificación en cuatro niveles; descarga auditada | `services/documents.py` |
| Búsqueda | FULLTEXT de MySQL con el filtro de acceso en la misma consulta. Los resultados citan el documento y la página | `services/retrieval.py` |
| Interfaz | **Asistente**: conversaciones, respuesta en vivo, botón para detener, citas `[n]` y el panel "De dónde sale". **Documentos**: subir, buscar, editar, descargar y eliminar. **Administración › IA**: autorización, límites y consumo. La pantalla **Hoy** muestra el estado real del asistente | `frontend/src/pages/` |

### Pruebas ejecutadas y resultados (22-12-2026)

| Prueba | Resultado |
|---|---|
| `pytest` completo | **62 correctas, 1 omitida** (la prueba con Claude real, que necesita clave y autorización de gasto) |
| `test_chat.py` (10): desactivado hasta la autorización, streaming y persistencia, historial reenviado sin cambios, cifrado en reposo, privacidad, filtros de acceso y clasificación, enmascaramiento, fallo y rechazo del proveedor, límites, `ai_usage` de solo inserción, permisos de miembro | Correctas |
| `test_documents.py` (7): extracción, tipo falso, bombas zip y entidades XML, cifrado y nombre saneado, límite de tamaño, visibilidad, aislamiento entre organizaciones y propiedad | Correctas |
| E2E de la fase 1 a través del proxy de Vite | **36/36** (sin regresiones) |
| E2E de las fases 2 y 3 a través del proxy: subida, rechazo de binario disfrazado, búsqueda, descarga idéntica al original, aislamiento entre organizaciones, asistente desactivado (409), autorización del propietario, fallo limpio sin clave (sin trazas), auditoría sin texto del documento, borrado | **19/19** |
| `bandit -r app` | Sin hallazgos |
| `pip-audit` | Sin vulnerabilidades conocidas |
| `tsc -b && vite build`; `oxlint` | Compila; lint sin errores (solo avisos) |

### Incidentes y correcciones

- `python-docx` no se instala en Python 3.14 (conflicto con `lxml`). Se sustituyó por `zipfile` + `defusedxml`, que además bloquea DTD y entidades.
- El filtro de la auditoría elimina las claves que contienen "token". Los campos se renombraron (`usage_in`, `usage_out`, `monthly_limit`) para que el consumo quede registrado.
- Un `ANTHROPIC_API_KEY=` vacío se habría tomado por una clave configurada; ahora se trata como ausente.
- Los miembros no podían listar departamentos para subir documentos. Se creó `GET /api/documents/departments`, que devuelve solo los nombres.

### Riesgos pendientes

| Riesgo | Mitigación prevista |
|---|---|
| Lo que se envía a Anthropic queda sujeto a sus condiciones de retención | Revisar el contrato o acuerdo de datos con Anthropic antes de producción y fijar el tope de clasificación que corresponda |
| El enmascaramiento es una red de seguridad, no una garantía: no detecta datos personales en texto libre | No subir información `restringido`. Ampliar los patrones según los datos reales de la empresa |
| El texto de los fragmentos se guarda sin cifrar en MySQL para poder buscar con FULLTEXT (el original y el chat sí van cifrados) | MySQL solo escucha en 127.0.0.1, con TLS y cuentas separadas. Valorar el cifrado del espacio de tablas (InnoDB) |
| El límite de mensajes por usuario se guarda en memoria | Persistirlo junto con el limitador de la fase 1 |
| No se ha hecho ninguna prueba con un proveedor de IA real | **Decisión del usuario (22-12-2026):** el proveedor definitivo se elegirá al final del proyecto. El usuario entregará entonces la configuración. Hasta entonces no se configura ninguna clave: el asistente sigue desactivado y, si se activa, falla de forma controlada. Ese día se escribirá el adaptador del proveedor elegido (interfaz `Provider` en `services/llm.py`) y se ejecutarán las pruebas reales |

### Limitaciones conocidas

- No hay OCR: un PDF escaneado queda en el estado `no_text` y no se usa en las respuestas.
- La búsqueda es léxica (FULLTEXT), no semántica: no hay *embeddings* ni vectores.
- No se puede asegurar que una respuesta del modelo sea correcta. Las citas permiten verificarla contra el documento.
