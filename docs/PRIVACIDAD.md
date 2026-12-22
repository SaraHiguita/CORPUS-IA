# Revisión de privacidad — CORPUS AI

Inventario técnico de tratamiento de datos personales y apoyo a los derechos de los titulares
(sección 28 y 5.4 del prompt maestro, Ley 1581 de 2012).

> **Esto no es una declaración de cumplimiento legal.** Describe lo que la plataforma hace
> técnicamente. Que la organización cumpla la Ley 1581 depende de su política de tratamiento, sus
> autorizaciones, sus contratos con encargados y su gestión, y requiere evaluación jurídica.

## 1. Inventario de datos personales

| Dato | Finalidad | Dónde | Protección | Conservación |
|---|---|---|---|---|
| Nombre, correo, roles, departamento | Identificar y autorizar | `users`, `memberships` | Acceso por permisos; aislamiento por organización | Mientras exista la cuenta |
| Contraseña | Autenticación | `users.password_hash` | Argon2id (no reversible) | Mientras exista la cuenta |
| Secreto MFA y códigos de recuperación | Segundo factor | `users`, `mfa_recovery_codes` | AES-256-GCM / hash | Hasta desactivar MFA |
| Sesiones (IP, navegador, fechas) | Seguridad, revocación | `user_sessions` | Solo la persona y `security:read` | Hasta vencer; historial |
| Actividad (auditoría) | Trazabilidad y seguridad | `audit_logs` | Inmutable, encadenada | Indefinida (obligación de trazabilidad: ver §4) |
| Conversaciones con el asistente | Prestar el servicio | `conversations`, `chat_messages` | Cifradas; solo su autor | Hasta que la persona las borre |
| Documentos y datos subidos | Consulta interna | almacenamiento cifrado | Cifrado, clasificación, visibilidad | Hasta su eliminación |
| Reuniones: grabación, transcripción, hablantes, informes | Actas, decisiones, compromisos | `meetings*`, almacenamiento | Cifrado, consentimiento explícito, acceso nominal | Según política de retención (grabaciones 30 días por defecto) |
| Autorizaciones de Teams/Meet/Zoom | Importar reuniones | `meeting_connections` | Tokens cifrados | Hasta desconectar |
| Solicitudes de privacidad | Atender derechos | `privacy_requests` | Texto cifrado | Indefinida (evidencia de atención) |
| Incidentes | Gestión de seguridad | `security_incidents` | Texto cifrado, inmutable | Indefinida |
| Respaldos | Recuperación | `%LOCALAPPDATA%\CorpusAI\backups` | Cifrado propio, acceso restringido | `BACKUP_KEEP_DAYS` (30) |

**No se trata**: biometría (no hay reconocimiento de voz ni de rostro; los hablantes son
etiquetas de la plataforma o nombres asignados por personas), ubicación precisa, datos sensibles
de forma intencional (pueden aparecer en documentos o reuniones que la organización suba).

## 2. Encargados y transferencias

| Encargado | Qué recibe | Cuándo | Control |
|---|---|---|---|
| Proveedor de IA (por definir al final del proyecto) | Preguntas, fragmentos de documentos y transcripciones autorizados | Solo si un propietario lo autoriza explícitamente | Techo de clasificación (lo «restringido» nunca sale), consentimiento por reunión, enmascarado de secretos, registro de uso |
| Microsoft / Google / Zoom | Nada que no tengan ya: la plataforma solo **lee** reuniones del usuario que conectó su cuenta | Cuando la persona conecta su cuenta | OAuth con permisos mínimos, tokens cifrados, revocables |

La transcripción de audio es local (faster-whisper): el audio no sale del servidor.

Si el proveedor de IA trata los datos fuera de Colombia hay **transferencia internacional**: la
organización debe evaluarla antes de autorizar el proveedor (pendiente: el proveedor se configurará
al final del proyecto).

## 3. Derechos de los titulares en la plataforma

| Derecho | Cómo |
|---|---|
| Consultar datos almacenados | Mi cuenta › «Descargar mis datos (JSON)»: perfil, roles y permisos, sesiones, actividad, conversaciones, documentos/datos/reuniones propios, tareas de agentes, integraciones y solicitudes |
| Consultar historial de actividad | Mi cuenta › Su actividad registrada |
| Consultar permisos | Incluidos en la descarga; roles visibles en el perfil |
| Revocar sesiones | Mi cuenta › Sesiones |
| Gestionar autorizaciones de integraciones | Reuniones › conectar/desconectar plataforma |
| Administrar memoria | Borrar conversaciones (el asistente no guarda memoria fuera de ellas) |
| Solicitar corrección, eliminación, revocación u otra | Mi cuenta › Nueva solicitud. Queda con fecha de vencimiento (10 días hábiles consultas, 15 reclamos; el cálculo salta fines de semana, **no** festivos) |
| Atención de solicitudes | Administración › Privacidad (permiso `privacy:manage`): en trámite, resolver con respuesta o rechazar con motivo. Vencidas resaltadas |

Las solicitudes **no se ejecutan automáticamente**: quien las atiende elimina o corrige con las
herramientas existentes y responde por escrito.

## 4. Eliminación: alcance real

Cuando se elimina un documento, conversación, reunión o conjunto de datos:

| Lugar | ¿Se elimina? |
|---|---|
| Base de datos (registro y contenido cifrado) | Sí |
| Archivo cifrado en disco | Sí |
| Índices de búsqueda (fragmentos, FULLTEXT) | Sí (borrado en cascada) |
| Datos derivados (análisis, informes, compromisos de reuniones) | Sí, con la reunión |
| Cachés | No hay cachés persistentes de contenido; la caché de prompts del proveedor de IA expira sola en minutos |
| Pasos de agentes (`agent_steps`) | **No**: tabla de solo anexado (evidencia de lo que hizo cada agente), cifrada; puede contener extractos de resultados de herramientas. Brecha conocida: ver `docs/REGISTRO.md` |
| Auditoría | **No**: inmutable; registra identificadores y acciones, no contenido |
| Respaldos | **No** hasta que vencen (máximo `BACKUP_KEEP_DAYS`) |

Estas excepciones se justifican por trazabilidad y seguridad, deben figurar en la política de
tratamiento de la organización y comunicarse al titular en la respuesta.

## 5. Pendientes para la organización

- Política de tratamiento y aviso de privacidad (la plataforma no los genera).
- Autorizaciones de los titulares para las finalidades anteriores.
- Contratos de transmisión/transferencia con el proveedor de IA y, si aplica, con Microsoft/Google/Zoom.
- Procedimiento interno de atención (responsables, canal alterno al de la plataforma). Desde la
  fase 9, el propietario puede registrar en Administración › Organización un **contacto de
  privacidad**; se muestra a cada persona en Mi cuenta › Privacidad. Registrar el contacto no
  sustituye el procedimiento ni la política.
- Registro de bases de datos ante la SIC si le aplica.

Ninguna de estas funciones técnicas, por sí sola, hace que la organización cumpla la Ley 1581 de
2012: el cumplimiento requiere una evaluación jurídica y los documentos anteriores.
