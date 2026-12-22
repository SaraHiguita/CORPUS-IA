# CORPUS AI — Arquitectura y decisiones de diseño

Documento vivo. Responde a los puntos 1–14 de la sección 31 del prompt maestro. Cada decisión que cambie se registra en [REGISTRO.md](REGISTRO.md).

## 1. Entorno verificado (21 dic 2026)

| Componente | Versión | Notas |
|---|---|---|
| Windows | 11 Pro 10.0.26300 | Sesión sin privilegios de administrador |
| Python | 3.14.11 | Entorno virtual en `backend/.venv` |
| Node.js / npm | 26.15.0 / 11.21.3 | |
| Git | 2.56.1 | Instalado con winget |
| MySQL | 8.4.9 LTS | Instancia local sin servicio, iniciada por scripts |
| MariaDB 10.4 (XAMPP) | — | Presente pero **no se usa** (no cumple MySQL 8) |

MySQL corre como proceso del usuario porque no hay permisos de administrador para registrar un servicio. Sus datos viven en `%LOCALAPPDATA%\CorpusAI\mysql`, fuera del repositorio. Si más adelante se dispone de administrador, puede registrarse como servicio sin cambiar la aplicación.

## 2. Vista general

```
Navegador (React + TS + Vite + Tailwind)
   │  HTTPS en producción · mismo origen (proxy de Vite en desarrollo)
   │  Cookies HttpOnly + token CSRF de doble envío
   ▼
FastAPI (Python)  ──►  Capa de dominio (servicios)  ──►  Repositorios (SQLAlchemy 2.0 ORM)  ──►  MySQL 8.4 (TLS)
   │                         │
   │                         ├─► Autorización (RBAC + ABAC) — siempre en el servidor
   │                         ├─► Auditoría y eventos de seguridad
   │                         ├─► Cifrado de campos (AES-256-GCM, claves fuera de la BD)
   │                         └─► (fases 2+) Gateway LLM · RAG · Agentes · Reuniones
   ▼
Almacenamiento de archivos (fase 3+): carpeta fuera del webroot, nombres aleatorios, cifrado
```

Principios aplicados: Zero Trust (cada solicitud se autentica y autoriza de nuevo), mínimo privilegio (en BD, en roles y en agentes), defensa en profundidad y separación de responsabilidades (rutas → servicios → repositorios; las rutas nunca construyen consultas).

## 3. Estructura de carpetas

```
CORPUS AI/
├─ backend/
│  ├─ app/
│  │  ├─ main.py                 # creación de la app, middlewares, routers
│  │  ├─ core/                   # config, seguridad, cifrado, errores, rate limit
│  │  ├─ db/                     # engine, sesión, base declarativa
│  │  ├─ models/                 # modelos ORM por dominio
│  │  ├─ repositories/           # acceso a datos, siempre filtrado por organización
│  │  ├─ services/               # lógica de dominio (auth, usuarios, auditoría…)
│  │  ├─ schemas/                # Pydantic (entrada/salida); extra="forbid"
│  │  ├─ api/                    # routers FastAPI + dependencias de autorización
│  │  ├─ ai/  agents/  rag/  documents/  meetings/  reports/   # fases 2–7
│  │  └─ cli.py                  # tareas administrativas (bootstrap)
│  ├─ alembic/                   # migraciones
│  ├─ tests/                     # unitarias, integración, seguridad, adversariales
│  ├─ requirements.txt
│  └─ .env.example
├─ frontend/
│  └─ src/{components,pages,layouts,hooks,services,contexts,types,utils,styles}
├─ scripts/                      # PowerShell: setup, start/stop, migraciones, pruebas
├─ docs/                         # arquitectura, registro, seguridad, privacidad
└─ decision/v2-pulso.html        # referencia visual aprobada
```

## 4. Análisis de riesgos principales

| Riesgo | Impacto | Control principal |
|---|---|---|
| Acceso entre organizaciones (IDOR, manipulación de `organization_id`) | Crítico | La organización sale siempre de la sesión autenticada; todos los repositorios exigen `org_id`; pruebas de aislamiento |
| Robo de sesión / XSS | Alto | Cookies HttpOnly + Secure + SameSite=Strict; CSP estricta; nada en localStorage |
| CSRF | Alto | SameSite=Strict + token de doble envío verificado en métodos que modifican |
| Fuerza bruta y enumeración | Alto | Bloqueo progresivo por cuenta, límite por IP, mensajes y tiempos uniformes |
| Robo de refresh token | Alto | Rotación en cada uso, detección de reutilización → revoca la sesión completa |
| Filtración de secretos | Crítico | `.env` fuera de Git, secretos generados al instalar, carpeta con ACL de propietario, nunca en logs |
| Inyección SQL | Crítico | ORM con parámetros; motor analítico (fase 4) solo con usuario `corpus_reader` y consultas validadas |
| Prompt injection / exfiltración por IA (fase 2+) | Crítico | Contenido externo marcado como datos no confiables; permisos verificados antes de construir el contexto; el modelo nunca decide permisos |
| Agentes con exceso de privilegios (fase 5) | Crítico | Identidad y herramientas por agente, aprobación humana para operaciones críticas |
| Grabación sin consentimiento (fase 6) | Crítico | Consentimiento registrado antes de capturar, indicador visible, retención por defecto limitada |

## 5. Políticas de acceso (RBAC + ABAC)

- **Permisos** con forma `recurso:acción` (p. ej. `users:read`, `users:manage`, `audit:read`, `security:manage`).
- **Roles del sistema** por organización: `owner`, `admin`, `security_officer`, `analyst`, `member`, `viewer`. Los roles se asignan por membresía (usuario ↔ organización).
- **ABAC** (fases 3+): atributos de departamento, espacio de conocimiento, clasificación del dato y propietario del recurso se evalúan después del RBAC.
- **Reglas fijas**: nadie puede asignarse a sí mismo un rol con más permisos de los que ya tiene; solo `owner` puede asignar `owner`; siempre debe quedar al menos un `owner` activo.
- Toda decisión se toma en `app/api/deps.py` y en los servicios; el frontend solo oculta lo que el usuario no puede usar.

## 6. Modelo de datos (fase 1)

| Tabla | Propósito |
|---|---|
| `organizations` | Inquilinos. `slug` único, estado activo/suspendido |
| `users` | Identidad global (email único). Hash Argon2id, MFA cifrado, contador de fallos, bloqueo |
| `memberships` | Usuario ↔ organización, con estado y departamento |
| `departments` | Departamentos por organización |
| `roles`, `permissions`, `role_permissions`, `membership_roles` | RBAC |
| `user_sessions` | Una por inicio de sesión: dispositivo, IP, expiración, revocación |
| `refresh_tokens` | Hash SHA-256, familia por sesión, marca de uso para detectar reutilización |
| `mfa_recovery_codes` | Hash de códigos de recuperación, un solo uso |
| `audit_logs` | Quién, organización, acción, recurso, resultado, cuándo. Encadenado por hash para detectar alteraciones |
| `security_events` | Eventos de seguridad (bloqueos, reutilización de tokens, accesos denegados) |

Las entidades del resto de fases (documentos, agentes, reuniones…) se añaden con migraciones en su fase, siempre con `organization_id` obligatorio, índice compuesto que empieza por `organization_id` y claves foráneas.

## 7. Aislamiento multiempresa

1. El token de acceso incluye la sesión y la organización activa; el servidor vuelve a validar en BD que la sesión sigue activa y que la membresía existe y está activa.
2. Los repositorios reciben `org_id` como argumento obligatorio y lo aplican en cada consulta. No existe un método «buscar por id» sin organización.
3. Cualquier `organization_id` que llegue del cliente se ignora; los esquemas Pydantic prohíben campos desconocidos.
4. Un recurso de otra organización responde 404 (no 403), para no confirmar su existencia.
5. Pruebas automáticas cubren acceso horizontal, vertical, entre organizaciones y manipulación de identificadores. Se ampliarán a RAG, cachés, agentes y reuniones en sus fases.

## 8. Estrategia de secretos y cifrado

- `scripts/init-env.ps1` genera `backend/.env` con secretos aleatorios (clave JWT, clave de cifrado de datos, pepper) y las credenciales de MySQL creadas por `setup-mysql.ps1`. El `.env` está en `.gitignore`; se versiona solo `.env.example`.
- Cifrado de campos sensibles (secreto TOTP, luego credenciales de integraciones y transcripciones) con **AES-256-GCM**. Cada valor cifrado incluye el identificador de la clave, lo que permite rotarlas.
- Contraseñas con **Argon2id** (argon2-cffi, parámetros por defecto de RFC 9106 «low memory»). Se rehashean si cambian los parámetros.
- Refresh tokens, tokens de recuperación y códigos MFA se guardan solo como hash.
- TLS obligatorio entre la aplicación y MySQL (`require_secure_transport=ON`, CA verificada).
- Nunca se registran contraseñas, tokens ni cuerpos de solicitudes en logs.

## 9. Autenticación y sesiones

- Inicio de sesión: email + contraseña → si tiene MFA, desafío TOTP (o código de recuperación) → sesión.
- **Access token** JWT HS256 de 10 minutos con `iss`, `aud`, `exp`, `iat`, `jti`, `sid`, `org`. Sin datos personales.
- **Refresh token** opaco de 256 bits, 12 horas de inactividad y 7 días de vida máxima por sesión, rotado en cada uso. Si se presenta uno ya usado, se revoca la sesión completa y se registra un evento de seguridad.
- Ambos viajan en cookies `HttpOnly; Secure; SameSite=Strict`. El refresh solo se envía a `/api/auth`.
- Bloqueo progresivo: tras 5 fallos, 1 minuto; cada fallo adicional duplica el tiempo hasta 1 hora. Límite adicional por IP.
- Respuestas de error idénticas para «usuario no existe» y «contraseña incorrecta», con verificación ficticia para igualar tiempos.

## 10. Pruebas de seguridad (estrategia)

Pytest contra la base `corpus_ai_test` (MySQL real, no SQLite, para probar el mismo motor). Grupos:
`test_passwords`, `test_auth_flow`, `test_mfa`, `test_sessions` (rotación, reutilización, revocación), `test_isolation` (horizontal, vertical, entre organizaciones, manipulación de ids), `test_web_security` (CSRF, cabeceras, CORS, tamaño de solicitudes, errores sin trazas), `test_audit` (cadena de hashes). Herramientas complementarias: `bandit` (análisis estático), `pip-audit` y `npm audit` (dependencias), búsqueda de secretos en el repositorio.

## 11. Fases y criterios de aceptación

| Fase | Se acepta cuando… |
|---|---|
| 1 Fundación segura | Login con Argon2id, MFA TOTP, sesiones rotables y revocables, RBAC, administración de usuarios por organización, auditoría encadenada; todas las pruebas de identidad, aislamiento y seguridad web pasan; frontend con login, MFA, sesiones y administración funcionando contra la API real |
| 2 Chat inteligente | Conversaciones persistidas por organización, streaming real desde un proveedor configurado, registro del proveedor usado, pruebas de aislamiento de conversaciones |
| 3 Inteligencia documental | Carga validada (MIME real, tamaño, nombres aleatorios), extracción y OCR, RAG con filtro de permisos antes de recuperar, citas por página; pruebas de path traversal y de inyección indirecta |
| 4 Inteligencia empresarial | Consultas analíticas validadas y ejecutadas solo con `corpus_reader`; gráficos e informes con datos reales |
| 5 Multiagente | Identidad, herramientas y límites por agente; aprobación humana; pruebas de abuso de herramientas |
| 6 Meeting Intelligence | Criterios 1–12 del punto 22.13 con grabaciones/transcripciones importadas |
| 7 Integraciones de reuniones | Cada plataforma probada realmente con credenciales oficiales; si no, se declara no disponible |
| 8 Seguridad avanzada | Pruebas adversariales, restauración de respaldos verificada, procedimiento de incidentes |
| 9 Producto completo | Centro de seguridad, administración e informes completos; documentación |

**Estado (22-12-2026).** Las fases 1 a 5 están implementadas. Falta lo siguiente:
- **Fase 2:** la prueba con un proveedor de IA real; el proveedor se elegirá al final del proyecto.
- **Fase 3:** el OCR, porque no hay un motor instalado. Los PDF escaneados quedan en el estado `no_text`.
- **Fase 4:** las preguntas en lenguaje natural y las recomendaciones con IA, que dependen del mismo proveedor.
- **Fase 5:** que los agentes trabajen de verdad con un modelo; también depende del proveedor. Hasta entonces, cada tarea termina con «proveedor no configurado». El agente de reuniones se habilita en la fase 6.

El detalle está en [REGISTRO.md](REGISTRO.md).

## 11b. Flujo de datos hacia el proveedor de IA (fases 2 y 3)

```
Usuario ─► POST /api/chat/messages
   1. ¿La organización autorizó la IA? (org_ai_settings.enabled; solo la activa un propietario)  ─ no ─► 409
   2. Límite por usuario y presupuesto mensual de tokens                                          ─ excedido ─► 429
   3. Recuperación: FULLTEXT + filtro de acceso del usuario + clasificación ≤ tope (nunca «restringido»)
   4. Enmascaramiento DLP del mensaje y de los fragmentos
   5. Petición a Claude: el sistema marca los documentos como datos y no como instrucciones; bloques `document` con citas; sin herramientas
   6. Streaming (SSE) hacia el navegador; el texto se muestra como Markdown sin HTML
   7. Se guardan el mensaje y la respuesta cifrados (AES-256-GCM), se registra ai_usage (solo inserción) y se audita con metadatos
```

El historial que se reenvía a Claude son los bloques exactos que devolvió el modelo, incluidos los de pensamiento. Un turno rechazado no se reenvía.

## 11c. Flujo de una consulta analítica (fase 4)

```
Usuario ─► POST /api/analytics/datasets/{id}/query  (cuerpo: QuerySpec, nunca SQL)
   1. Sesión, CSRF y permiso analytics:use
   2. Conjunto visible para el usuario (organización + visibilidad)                   ─ no ─► 404
   3. Pydantic estricto (campos extra prohibidos) + validación contra los tipos de columna ─ inválida ─► 422
   4. Límite de 60 consultas por minuto y usuario                                       ─ excedido ─► 429
   5. Compilación con SQLAlchemy: claves c0…cN, json_extract y parámetros enlazados
   6. Ejecución con corpus_reader (solo SELECT), sesión READ ONLY, max_execution_time 10 s ─ excedido ─► 422
   7. Auditoría analytics.query con la huella de la consulta y los recuentos, nunca valores
```

Los indicadores y los informes (Excel y PDF) reutilizan el mismo camino. Cuando se conecte la IA, solo podrá producir un `QuerySpec`, que pasará por los pasos 2 a 7.

## 11d. Sistema multiagente (fase 5)

```
Usuario ─► POST /api/agents/{agente}/executions  (texto de la tarea)
   1. Permiso agents:use, agente activo y disponible, IA autorizada por la organización ─ no ─► 409
   2. Límites: 2 tareas abiertas y 10 encargos cada 10 min por usuario; presupuesto mensual ─ excedido ─► 429
   3. Se congelan las herramientas (catálogo ∩ configuración de la organización) y los límites de la ejecución
   4. Hilo de trabajo (máx. 4 a la vez). En cada turno:
        a. ¿Cancelada? ¿Agente desactivado? ¿Pasos, tokens, tiempo o presupuesto agotados?  ─ sí ─► fin
        b. El modelo propone llamadas a herramientas (nunca SQL, archivos, red ni configuración)
        c. Por cada llamada: ¿herramienta permitida? (si no: denegada + evento de seguridad; a la 3.ª se bloquea)
           → se recargan la membresía y los permisos del usuario desde la base de datos
           → argumentos validados con un esquema cerrado
           → escritura: se detiene y espera la aprobación explícita del usuario
           → se ejecuta con los mismos servicios, filtros de acceso y auditoría que la web
           → resultado enmascarado (DLP) y entregado al modelo como dato, no como instrucción
   5. Respuesta final cifrada; cada paso queda en agent_steps (solo inserción; solo cambia el estado)
```

- **Identidad:** cada operación se audita con `actor_type = agent`, el agente y el usuario por cuyo encargo actúa.
- **Supervisor:** su única herramienta es delegar. Los subagentes trabajan con los permisos del mismo usuario, solo pueden leer (sin escrituras ni aprobaciones) y no pueden volver a delegar. Comparten el presupuesto de tiempo y tokens de la tarea principal.
- **Proveedor intercambiable:** el runtime solo conoce `ToolSpec`, `ToolCall`, `ToolOutcome` y `AgentTurn` (`services/llm.py`). Cambiar de proveedor implica escribir un adaptador, sin tocar agentes, herramientas ni aprobaciones.
- **Reinicio del servidor:** las ejecuciones que estaban a mitad de un turno se marcan como interrumpidas al arrancar. Las que esperan una aprobación sobreviven, porque su estado está guardado.

## 12–14. Meeting Intelligence (diseño previo)

- **Servicios desacoplados** (punto 22.12) detrás de interfaces: `MeetingConnector` (Teams, Meet, Zoom, presencial, importación), `SpeechToTextService` (proveedor local o externo intercambiable), `SpeakerDiarizationService`, `MeetingAnalysisAgent`, `MeetingReportService`, `MeetingPrivacyService`.
- **Capacidades reales de integración** (a verificar en la fase 7 con cuentas de prueba): Microsoft Teams expone transcripciones y grabaciones mediante Microsoft Graph con permisos de aplicación aprobados por el administrador del tenant; Zoom ofrece grabaciones en la nube y transcripciones por API, y bots en reuniones mediante su SDK con aprobación del anfitrión; Google Meet expone artefactos (grabaciones, transcripciones) mediante la Meet REST API para cuentas Workspace con las funciones habilitadas. Ninguna integración se declarará funcional sin una prueba real.
- **Consentimiento**: no se inicia captura sin un registro `MeetingConsents` (quién autorizó, base, fecha). La sala muestra siempre un indicador de captura y permite pausar o detener.
- **Grabaciones y transcripciones**: cifradas en reposo (AES-256-GCM), acceso auditado (reproducción y descarga), retención configurable por separado para grabación, transcripción, informe, compromisos y datos derivados. Por defecto, la grabación original no se conserva más de 30 días.
- **Sin biometría de voz**: los hablantes se etiquetan «Participante 1…» salvo que la plataforma entregue la identidad.
- **Veracidad**: el informe distingue hechos, decisiones confirmadas, propuestas, interpretaciones y elementos pendientes de confirmación, y cada decisión o compromiso enlaza a su marca de tiempo.

## Limitaciones conocidas

- El limitador de intentos por IP vive en memoria: correcto para una sola instancia; con varias se debe mover a almacenamiento compartido.
- El certificado TLS de MySQL es autogenerado: se valida la CA, pero no el nombre del host.
- La recuperación de cuenta por correo requiere configurar SMTP. Mientras no esté configurado, la recuperación la hace un administrador de la organización (queda auditada).
- Cumplimiento normativo (Ley 1581 de 2012 y otras): el diseño lo facilita, pero no se declara cumplimiento sin una evaluación legal.
