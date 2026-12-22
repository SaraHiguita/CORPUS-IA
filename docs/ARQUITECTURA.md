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

**Estado (22-12-2026).** Las fases 1 a 9 están implementadas. Falta lo siguiente:
- **Fase 2:** la prueba con un proveedor de IA real; el proveedor se elegirá al final del proyecto.
- **Fase 3:** el OCR, porque no hay un motor instalado. Los PDF escaneados quedan en el estado `no_text`.
- **Fase 4:** las preguntas en lenguaje natural y las recomendaciones con IA, que dependen del mismo proveedor.
- **Fase 5:** que los agentes trabajen de verdad con un modelo; también depende del proveedor. Hasta entonces, cada tarea termina con «proveedor no configurado».
- **Fase 6:** la transcripción local funciona y está probada con audio real. El análisis con IA (propuestas de temas, decisiones y compromisos) y el chat de la reunión dependen del proveedor; hasta entonces terminan con «proveedor no configurado» y no guardan nada. 
- **Fase 7:** los conectores con Teams, Google Meet y Zoom están construidos y probados contra respuestas simuladas con la forma de la documentación oficial, pero **no se han probado con cuentas reales** (no hay aplicaciones registradas ni cuentas de prueba). Ninguno se declara funcional: la interfaz los muestra «sin verificar» hasta que una llamada real a la plataforma tenga éxito. El procesamiento en tiempo real durante la reunión no se implementó (ver 11f).
- **Fase 8:** respaldos cifrados con restauración verificada, gestión de incidentes, detección, centro de seguridad, derechos de los titulares y pruebas de penetración automatizadas sobre todas las rutas. Las pruebas adversariales cubren los controles alrededor del modelo; falta medir la reacción de un modelo real ante inyecciones (depende del proveedor). Sin copia fuera del equipo automatizada (ver 11g).
- **Fase 9:** bases de conocimiento, comparación de documentos, adjuntos y alcance en el chat, exportación de conversaciones, configuración de la organización, gestión de departamentos, centro de informes con informe de riesgos, carga diferida de páginas y documentación de instalación y uso (ver 11h). La búsqueda sigue siendo de texto completo (sin búsqueda semántica) y las tablas o gráficos generados en el chat dependen del proveedor de IA.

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

## 11e. Meeting Intelligence (fase 6)

```
Entrada (una de tres, todas con consentimiento declarado antes):
  · Transcripción importada (VTT, SRT, TXT, DOCX)  ── se analiza el texto ──────────────────────────────┐
  · Grabación subida (audio o video ≤ 250 MB)       ── decodificador aislado ─► PCM 16 kHz ─► Whisper local ─┤
  · Captura presencial (micrófono del navegador)    ── WAV 16 kHz cada 15 s ─► Whisper local ──────────────┤
                                                                                                          ▼
                    Segmentos cifrados (AES-256-GCM) con marca de tiempo y «Hablante no identificado»
                                                                                                          │
     Personas: corrigen el texto (se guarda el original), renombran hablantes, registran elementos ◄──────┤
     IA (si la organización, la política, la clasificación y el consentimiento lo permiten):              │
        transcripción redactada (DLP) como documento ─► salida JSON con esquema cerrado                    │
        ─► se descarta lo que no cita una frase literal de la reunión ─► propuestas sin confirmar ◄───────┘
                                                                                                          │
     Informes (9 formatos, solo lo confirmado como hecho) ─► PDF, DOCX, XLSX · Seguimiento · Chat de la reunión
```

| Servicio del punto 22.12 | Dónde está |
|---|---|
| MeetingManager, MeetingPrivacyService, MeetingActionItemsService, MeetingHistoryService | `services/meetings.py` (acceso, consentimiento, participantes, elementos, seguimiento, comparación, búsqueda, conservación) |
| SpeechToTextService | `meetings/stt.py`: interfaz `Engine` y motor `WhisperEngine` (faster-whisper local); se cambia con `set_engine` sin tocar el resto |
| AudioCaptureService | `frontend/src/pages/meetings/recorder.ts` y `public/capture-worklet.js` (navegador) + `capture_*` en el servicio |
| MeetingTranscriptionService | `meetings/jobs.py` (cola: 1 hilo de transcripción y 2 de análisis) y `meetings/transcripts.py` (importación) |
| MeetingAnalysisAgent | `meetings/analysis.py` y el agente «reuniones» de la fase 5 (herramientas de solo lectura) |
| MeetingReportService | `meetings/reports.py` |
| MeetingAuditService | la auditoría encadenada común (acciones `meetings.*`) |
| MeetingConnector | connectors/ (fase 7, ver 11f) |
| SpeakerDiarizationService | **No implementado.** La diarización por voz no se hace (sin biometría); los nombres de hablante vienen de la plataforma o los asigna una persona |

- **Acceso:** una reunión la ven su responsable y las personas con quienes la comparte (lectura o edición). Cualquier otra persona recibe 404, también los administradores, que solo ven metadatos y pueden eliminarla (por ejemplo, ante una solicitud de supresión) sin ver su contenido.
- **Consentimiento:** tres alcances independientes (grabar, transcribir, analizar con IA). Sin el alcance necesario, la operación se rechaza con 409 y se audita. Las declaraciones son de solo inserción: triggers de MySQL impiden modificarlas o borrarlas.
- **Decodificación aislada:** los archivos subidos se decodifican en un subproceso `python -I` con argumentos fijos, el archivo por la entrada estándar (nunca una ruta), límite de duración y de tiempo. Si el archivo está malformado, falla el subproceso, no el servidor.
- **Conservación:** cinco plazos independientes (grabación 30 días, transcripción 365, informes 730, compromisos 730, datos derivados 365). Se aplican al arrancar, cada hora y con `python -m app.cli apply-retention`, y se auditan como acción del sistema. La organización puede decidir no conservar grabaciones: el audio se transcribe en memoria y se descarta.
- **Veracidad:** la IA nunca escribe hechos. Sus propuestas quedan «sin confirmar» hasta que una persona las revisa; los informes las presentan aparte y marcadas. Nunca sobrescribe un texto escrito por una persona.

## 11f. Integraciones con plataformas de reunión (fase 7)

```
Administrador (integrations:manage)                         Persona (meetings:use)
  registra la aplicación OAuth de su organización              POST /api/connectors/{p}/authorize
  en Entra ID / Google Cloud / Zoom Marketplace                  ─► state (32 bytes, hash en BD, 10 min, un solo uso,
  y guarda client ID + secreto (cifrado, solo escritura)            atado a persona + organización + sesión) + PKCE S256
                                                                 ─► inicio de sesión oficial de la plataforma
                                                               /integraciones/callback (página web) ─► POST oauth/complete
                                                                 ─► canje del código con el verificador PKCE
                                                                 ─► tokens cifrados (AAD: organización + conexión + uso)
                                                               GET  meetings  ─► reuniones de su cuenta (solo lectura)
                                                               GET  artifacts ─► transcripciones / grabaciones listas
                                                               POST import    ─► consentimiento declarado ─► reunión propia
                                                                                 ─► mismo flujo de la fase 6 (importar
                                                                                    transcripción / transcribir grabación)
```

| Plataforma | API oficial y permisos (delegados, solo lectura) | Qué ofrece | Qué no |
|---|---|---|---|
| Microsoft Teams | Microsoft Graph v1.0: `calendarView`, `onlineMeetings?$filter=JoinWebUrl`, `transcripts/{id}/content` (VTT; si el inquilino desactiva la atribución de hablantes, texto sin nombres), `recordings/{id}/content`. Permisos: User.Read, Calendars.ReadBasic, OnlineMeetings.Read, OnlineMeetingTranscript.Read.All, OnlineMeetingRecording.Read.All (solo si se habilitan grabaciones), offline_access | Transcripción con nombres; grabación MP4 (solo la descarga quien organizó) | Revocación del token: Microsoft no ofrece endpoint; se borran los tokens y la persona retira el consentimiento en su cuenta |
| Google Meet | Meet REST API v2: `conferenceRecords`, `transcripts`, `transcripts/{id}/entries`, `participants`. Permiso: meetings.space.readonly (sensible) + openid email | Transcripción con nombres (las entradas se convierten a WebVTT sin añadir nada) | Grabación: está en Drive y exige el permiso restringido drive.readonly; no se pide. Google borra los registros a los 30 días |
| Zoom | REST v2: `users/me/recordings` (máx. un mes por consulta), `meetings/{uuid}/recordings`. OAuth de usuario con PKCE; el secreto va como Basic; los refresh tokens rotan | Transcripción de audio (VTT); grabación de solo audio (M4A) | Grabaciones locales (no están en la API) |

- **Lo que no se hace:** entrar a una reunión, pedir o guardar contraseñas de cuentas o de reuniones, eludir salas de espera o restricciones de grabación, usar permisos de aplicación (que leerían reuniones de toda la organización).
- **Tiempo real:** no se implementó. Teams exige un bot de medios alojado en Azure con Windows Server; Zoom, una aplicación del Meeting SDK o RTMS revisada por Zoom y aprobada por el anfitrión; la API de medios de Meet está en vista previa para desarrolladores. Ninguna de esas vías es posible en este entorno ni sin aprobación de cada plataforma. Se procesa la transcripción o la grabación oficial al terminar la reunión.
- **Red saliente:** solo HTTPS y solo a los dominios de cada plataforma; las redirecciones se siguen a mano (máx. 3), solo a esos dominios y sin la cabecera de autorización si cambia el host; tamaño máximo por descarga (5 MB transcripción, 250 MB grabación); los registros de `httpx` se limitan a advertencias para no escribir URL con parámetros firmados. De las respuestas de error solo se conserva un código con forma de identificador; el cuerpo nunca se devuelve ni se registra.
- **Errores:** 401 de la plataforma o refresh rechazado ⇒ la conexión pasa a «expirada» y se pide reconectar; 403 ⇒ `platform_permission` con el código de la plataforma (por ejemplo `GraphAccessToTranscriptsDisabled`); 404, 429, 5xx, tiempo agotado y fallo de red tienen códigos propios. Cada fallo se audita sin contenido.
- **Prueba real:** `last_success_at` (importación correcta) y `last_check_*` («Comprobar con mi cuenta» del administrador) solo cambian tras una respuesta real de la plataforma. Mientras estén vacíos, la interfaz muestra «Sin verificar».
- **Proveedor intercambiable:** el resto del sistema solo conoce `MeetingConnector` (`connectors/base.py`); una plataforma nueva es un adaptador más en el registro.

## 11g. Seguridad avanzada y operación (fase 8)

| Pieza | Dónde | Notas |
|---|---|---|
| Respaldos cifrados | `backend/app/ops/container.py`, `backend/app/ops/backup.py`, `scripts/backup.ps1` | AES-256-GCM por bloques autenticados (posición + cabecera + marca final); `mysqldump` con la cuenta de solo lectura `corpus_backup`; sin archivos temporales en claro. Procedimiento en [RESPALDOS.md](RESPALDOS.md) |
| Verificación por restauración | `backup.check_container` | Carga real en `corpus_ai_restore` con `corpus_restore` (solo puede tocar esa base), compara filas, recalcula la cadena de auditoría, descifra archivos y campos. Solo entonces «verificada» |
| Registro de respaldos | `backup_records` + `.json` adjunto | Sin borrados (trigger); depuración marca «eliminada». Tras una restauración el registro se reconstruye desde los `.json` |
| Incidentes | `services/security.py`, `api/routes_security.py` | Etapas que solo avanzan; cierre bloqueado sin contención, causa raíz, medidas, verificación y decisión de notificación; línea de tiempo de solo anexado y cifrada. [INCIDENTES.md](INCIDENTES.md) |
| Contención | `security.contain` | Cerrar sesiones, suspender (reutiliza las reglas antiescalada de `update_member`), revocar conexiones de Teams/Meet/Zoom |
| Detección | `security.run_detection` (cada hora en el ciclo de mantenimiento y bajo demanda) | Umbrales sobre la auditoría de la última hora; eventos `detection.*` deduplicados. Sondeo de identificadores en el middleware (`resource_probing`) |
| Centro de seguridad | `GET /api/admin/security/overview` | MFA, sesiones, eventos por severidad, incidentes abiertos, cadena de auditoría (verificación cacheada 10 min), estado de respaldos (solo metadatos), retención |
| Derechos de los titulares | `services/privacy.py` | Exportación JSON de los propios datos; solicitudes con vencimiento (Ley 1581: 10/15 días hábiles, sin festivos) atendidas con `privacy:manage`. [PRIVACIDAD.md](PRIVACIDAD.md) |
| Pruebas | `tests/test_pentest.py`, `test_ai_adversarial.py`, `test_security_ops.py`, `test_backup.py` | Matriz completa en [SEGURIDAD.md](SEGURIDAD.md) |

Claves: `BACKUP_ENCRYPTION_KEY` es independiente de `DATA_ENCRYPTION_KEYS`; ninguna viaja en el
respaldo. Sin ambas, un respaldo no se puede usar: deben custodiarse fuera del servidor.

## 11h. Producto completo (fase 9)

| Pieza | Regla de diseño | Dónde |
|---|---|---|
| Bases de conocimiento | Agrupan documentos; **nunca conceden acceso**. Cada lista, recuento, búsqueda y respuesta vuelve a aplicar `access_filter` y el techo de clasificación, así que dos personas ven recuentos distintos de la misma base | `services/knowledge.py`, tablas `knowledge_bases` y `knowledge_base_documents` (migración `0008`) |
| Comparación de documentos | Diferencia textual (`difflib`) entre los fragmentos extraídos, línea a línea, con límites de tamaño. Sin IA ni interpretación; auditada sin contenido | `knowledge.compare`, `GET /api/documents/compare` |
| Adjuntos en el chat | Hasta 5 documentos visibles para quien pregunta; se valida en el backend la visibilidad (404), la clasificación permitida (409) y el número (422). Un adjunto tiene prioridad sobre el alcance por base | `services/chat.py`, `retrieval.leading` |
| Exportación de conversaciones | Markdown, Word o PDF. La etiqueta de clasificación es la más alta entre «interno» y los documentos citados o adjuntos; se audita el formato, no el contenido | `services/chat_export.py` |
| Configuración de la organización | Nombre, clasificación propuesta al subir y contacto de privacidad; solo `org:manage` (propietario) | `routes_admin.py`, `pages/admin/OrganizationAdmin.tsx` |
| Departamentos | Renombrar; eliminar solo si no tiene personas ni documentos (409 `department_in_use`), para no dejar permisos huérfanos | `services/organizations.py` |
| Centro de informes | Reúne informes existentes (indicadores, análisis guardados, reuniones, agentes) y añade el informe de riesgos: solo hechos ya registrados — indicadores fuera de meta o con anomalías, riesgos **confirmados** de reuniones visibles y compromisos vencidos. No inventa riesgos | `services/report_center.py`, `pages/Reports.tsx` |
| Rendimiento | Cada página se carga bajo demanda (`React.lazy`); el paquete inicial bajó de 581 kB a 284 kB | `App.tsx` |

La navegación sigue siendo la barra superior del diseño Pulso (decisión de diseño), no una barra lateral.

## Limitaciones conocidas

- El limitador de intentos por IP vive en memoria: correcto para una sola instancia; con varias se debe mover a almacenamiento compartido.
- El certificado TLS de MySQL es autogenerado: se valida la CA, pero no el nombre del host.
- La recuperación de cuenta por correo requiere configurar SMTP. Mientras no esté configurado, la recuperación la hace un administrador de la organización (queda auditada).
- Cumplimiento normativo (Ley 1581 de 2012 y otras): el diseño lo facilita, pero no se declara cumplimiento sin una evaluación legal.
- Detección por umbrales simples: produce falsos positivos y no ve ataques lentos; los umbrales se ajustan en `services/security.py`.
- Respaldos solo en el mismo equipo; la copia externa es manual (ver RESPALDOS.md §5).
