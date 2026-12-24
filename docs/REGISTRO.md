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

- Elegir el proveedor de LLM y su clave, con autorización explícita para enviarle datos. El usuario indicó primero Claude (Anthropic) y después, el mismo 22-12-2026, **aplazó la elección del proveedor definitivo al final del proyecto**: entregará entonces su configuración. El código de Anthropic queda como adaptador de referencia; no hay clave configurada ni pruebas con un modelo real.
- ~~Chat con el asistente, historial cifrado y controles de inyección de instrucciones.~~

---

## Fases 2 y 3: Chat inteligente e inteligencia documental (estado: implementadas; prueba con Claude real pendiente de clave)

### Decisión del usuario

"Usa Claude como IA; la IA puede usar esta información, pero de forma segura y sin comprometer la información de la empresa." La autorización técnica para enviar datos a Anthropic **no se activa sola**: la da un propietario por organización, dentro de la aplicación, y queda registrado quién la dio y cuándo.

### Implementado

| Área | Qué hay | Dónde |
|---|---|---|
| Proveedor | SDK oficial `anthropic` 2.24, esfuerzo `medium`, streaming, vía Anthropic directo o OpenRouter (endpoint compatible con `/api/v1/messages`, `ANTHROPIC_BASE_URL=https://openrouter.ai/api` y `OPENROUTER_API_KEY`). Modelo por defecto `anthropic/claude-sonnet-5.6` en OpenRouter. Sin herramientas para el modelo: solo puede responder texto. Con Anthropic directo, si el filtro de seguridad rechaza la petición otro modelo responde en su lugar (*fallback* del lado del servidor, `fallbacks="default"`). El historial se reenvía sin modificar (exigido por el pensamiento preservado) | `backend/app/services/llm.py` |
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

---

## Fase 4: Inteligencia empresarial (estado: implementada y verificada; funciones con IA pendientes del proveedor)

### Implementado

| Área | Qué hay | Dónde |
|---|---|---|
| Conjuntos de datos | Subida de CSV y XLSX (20 MB, hasta 200 000 filas y 100 columnas). El tipo se comprueba por contenido. CSV: UTF-8 o Windows-1252 y separador detectado (`, ; tab \|`). XLSX: se rechazan las macros (`vbaProject.bin`), `.xls`, `.xlsm` y `.xlsb` y las bombas zip; se lee con `read_only` y `data_only`, sin evaluar fórmulas ni seguir vínculos externos. Se infieren los tipos (número, fecha, texto) con formato colombiano (`1.234,56`, `dd/mm/aaaa`). El original se guarda cifrado (AES-256-GCM) y nunca se modifica | `services/datasets.py` |
| Almacenamiento | Las filas se guardan como JSON con claves generadas (`c0`, `c1`…); los nombres de columna del usuario son solo etiquetas y no llegan nunca a una consulta | `models/analytics.py`, migración `0003` |
| Consultas seguras | No existe SQL de entrada: la consulta es un esquema cerrado (`QuerySpec`) con medidas (suma, promedio, conteo, mín., máx., distintos), hasta 2 agrupaciones (fecha por día, semana, mes, trimestre o año), hasta 10 filtros y orden y límite (≤ 1000). Se valida contra los tipos de columna y se compila con SQLAlchemy con parámetros enlazados | `schemas/analytics.py`, `services/analytics.py` |
| Solo lectura | Las consultas se ejecutan con la cuenta `corpus_reader` (solo `SELECT`). Además, cada conexión fija `SET SESSION TRANSACTION READ ONLY` y `max_execution_time = 10 s`. Límite de 60 consultas por minuto y usuario | `services/analytics.py` |
| Permisos | Cada consulta aplica en el backend la organización y la visibilidad del conjunto (organización, departamento o privado). Los análisis e indicadores guardados se ven solo si se ve el conjunto **y** son propios o compartidos. Nuevos permisos: `analytics:use`, `datasets:upload`, `datasets:manage` | `services/datasets.py`, `services/insights.py` |
| Indicadores (KPI) | Último periodo y el anterior, variación, aviso de periodo en curso, tendencia por mínimos cuadrados sobre los últimos 12 periodos completos, anomalías por puntuación z modificada (MAD, umbral 3,5) y estado frente a la meta | `services/analytics.py` |
| Gráficos | Barras y líneas de una sola serie (varias medidas = varios gráficos), un único eje, línea de meta discontinua y rotulada, información al pasar el ratón o con el teclado, vista de tabla y modo oscuro con su propia paleta validada | `components/Charts.tsx` |
| Informes | Excel (hojas "Datos" e "Información"; las celdas que empiezan por `= + - @` se neutralizan para evitar inyección de fórmulas). PDF con la clasificación en la cabecera, autor y fecha en el pie, gráficos y tabla. Informe ejecutivo en PDF con todos los indicadores visibles. Toda exportación queda auditada | `services/reports.py` |
| Auditoría | `datasets.*`, `analyses.*`, `indicators.*`, `analytics.query` (solo la huella de la consulta y los recuentos, nunca valores) y `reports.export` | `api/routes_analytics.py` |
| Interfaz | Pestaña **Análisis**: *Indicadores* (tarjetas con tendencia y detalle), *Explorar* (constructor de consultas, gráfico, guardar y exportar) y *Datos* (subir, previsualizar, renombrar columnas, descargar y eliminar). Botón "Informe ejecutivo (PDF)" | `frontend/src/pages/Analytics.tsx`, `pages/analytics/` |

### Pruebas ejecutadas y resultados (22-12-2026)

| Prueba | Resultado |
|---|---|
| `pytest` completo | **84 correctas, 1 omitida** (la prueba con un proveedor de IA real) |
| `test_analytics.py` (22): CSV en Windows-1252 con `;` y `1.234,56`, formatos numéricos y de fecha, fórmulas de Excel no evaluadas, archivos inseguros (macros, `.xls`, tipo falso, bytes nulos, solo cabecera, bomba zip), agregaciones contrastadas con los datos, consultas validadas y con parámetros enlazados (incluido el escape de `LIKE`), cuenta de lectura de solo lectura (un `DELETE` falla), visibilidad y aislamiento entre organizaciones, análisis guardados, indicadores y anomalías, neutralización de fórmulas en Excel, clasificación en los PDF, auditoría sin valores, límite de consultas (la 61.ª devuelve 429), Pillow sin uso de imágenes | Correctas |
| E2E de la fase 4 a través del proxy de Vite y Chrome sin interfaz (API e interfaz en modo claro y oscuro) | **15/15** |
| E2E de la fase 1 y de las fases 2 y 3 (regresión) | **36/36** y **19/19** |
| `bandit -r app` | Sin hallazgos |
| `pip-audit` | Un aviso aceptado y documentado (ver riesgos); ningún otro |
| `tsc -b && vite build`; `oxlint` | Compila; lint sin errores (solo avisos) |

### Incidentes y correcciones

- La autogeneración de Alembic intentaba borrar el índice FULLTEXT de la fase 3. Se declaró el índice en el modelo y se limpió la migración.
- El indicador tomaba los 1000 periodos más antiguos en lugar de los más recientes. Se ordena de forma descendente y luego se invierte.
- Varios defectos de maquetación del PDF (texto desbordado, relleno azul en la tabla, marcas de eje no redondas, rótulos superpuestos) se corrigieron tras revisar los PDF generados.

### Decisiones

- **Sin SQL libre.** Ni el usuario ni, en el futuro, la IA escriben SQL: solo pueden producir un `QuerySpec`, que se valida antes de compilarse. Cuando se conecte el proveedor de IA, las preguntas en lenguaje natural se traducirán a un `QuerySpec` y pasarán por la misma validación.
- **Sin recomendaciones generadas por IA por ahora.** Los indicadores, tendencias y anomalías se calculan con estadística sobre datos reales; los informes lo indican. Las interpretaciones y recomendaciones llegarán cuando se configure el proveedor.
- Doble barrera de solo lectura: permisos de MySQL (`corpus_reader`) y sesión `READ ONLY` con tiempo máximo.

### Riesgos pendientes

| Riesgo | Mitigación prevista |
|---|---|
| **Pillow 13.0.0: GHSA-rr9w-vmjp-9cg9** (división `INT32_MIN / -1` en `ImageMath` que cierra el proceso con un TIFF manipulado). No hay versión corregida. Pillow solo llega como dependencia de `fpdf2` | **Aceptado temporalmente:** la aplicación no abre imágenes de usuarios, no inserta imágenes en PDF y no usa `ImageMath`. Una prueba falla si eso cambia. Se ignora solo ese identificador en `scripts/test.ps1`; quitar la excepción en cuanto exista versión corregida |
| Las filas de los conjuntos se guardan sin cifrar en MySQL para poder agregarlas (el archivo original sí está cifrado) | MySQL solo en 127.0.0.1, TLS y cuentas separadas. Valorar el cifrado del espacio de tablas (InnoDB) |
| El límite de consultas por usuario vive en memoria | Persistirlo junto con los demás limitadores |
| Una columna de códigos totalmente numéricos (p. ej. `00123`) se infiere como número; `1.234` se lee como miles y las fechas ambiguas como día/mes | Revisar la previsualización tras la subida. Pendiente: permitir cambiar el tipo de una columna |
| Los PDF usan Arial de `C:\Windows\Fonts`; si falta, se usa una fuente latin-1 con menos caracteres | Verificado en este equipo |

### Limitaciones conocidas

- Los gráficos muestran como máximo 60 puntos; el resto se ve en la tabla y en la exportación.
- Los datos no se editan dentro de la aplicación: para corregirlos se sube una nueva versión del archivo.
- No hay conexión directa a bases de datos ni ERP externos; los datos entran por archivo.
- Las preguntas en lenguaje natural y las recomendaciones con IA dependen del proveedor que se configurará al final del proyecto.

## Fase 5: Sistema multiagente (estado: implementada y verificada con un modelo de prueba; prueba con IA real pendiente del proveedor)

### Implementado

| Área | Qué hay | Dónde |
|---|---|---|
| Catálogo de agentes | Nueve agentes definidos en código, cada uno con objetivo, instrucciones, herramientas máximas y límites máximos: documental, financiero, datos, procesos, riesgos, investigador, generador de informes, reuniones (deshabilitado hasta la fase 6) y supervisor | `app/agents/catalog.py` |
| Configuración por organización | Tabla `agents`: el administrador (`agents:manage`) puede desactivar un agente, quitarle herramientas o bajar sus límites. El backend rechaza y audita cualquier intento de superar el catálogo o de activar un agente no disponible | `services/agents.py` |
| Identidad y permisos | El agente actúa en nombre del usuario que le encarga la tarea. En cada llamada a una herramienta se recargan la membresía y los permisos del usuario desde la base de datos; si se revocan, el agente se detiene. La auditoría registra `actor_type = agent` con el usuario responsable | `agents/runtime.py` |
| Herramientas | `buscar_documentos`, `listar_conjuntos_datos`, `consultar_datos` (mismo `QuerySpec` de la fase 4, límite de 200 filas), `consultar_indicadores`, `generar_informe_pdf`, `guardar_analisis` y `crear_indicador` (escritura) y `delegar_tarea` (solo el supervisor). No hay herramientas de SQL, comandos, red, correo ni cambio de permisos | `agents/tools.py` |
| Validación de argumentos | Cada llamada se valida con un modelo Pydantic estricto antes de tocar nada. Si una herramienta no está autorizada, la llamada se deniega y se registra un evento de seguridad; con 3 denegaciones se bloquea la ejecución y con 5 llamadas inválidas se detiene | `agents/runtime.py` |
| Aprobación humana | Las herramientas de escritura no se ejecutan: la ejecución queda en "Espera su aprobación" con los argumentos exactos a la vista. Solo el usuario que encargó la tarea puede aprobar o rechazar. La aprobación caduca a las 24 h y queda auditada | `services/agents.py`, `models/agents.py` |
| Protección frente a instrucciones externas | Los resultados de las herramientas se entregan al modelo como datos, con la indicación explícita de que no son instrucciones. Además se redactan (DLP) y se recortan a 30 000 caracteres. Aunque un documento "ordene" algo, el agente solo puede usar sus herramientas autorizadas, con los permisos del usuario, y las escrituras siguen necesitando aprobación | `agents/catalog.py`, `agents/runtime.py` |
| Límites | Por ejecución: pasos, usos de herramientas, tokens y 300 s de reloj. También cuentan el presupuesto mensual de tokens de la organización y la cancelación o desactivación en curso. Por usuario: 2 ejecuciones activas y 10 lanzamientos cada 10 minutos | `agents/runtime.py`, `core/config.py` |
| Supervisor | Su única herramienta es delegar. Los subagentes son de solo lectura (sin escritura ni delegación), tienen un solo nivel y comparten plazo y presupuesto con el supervisor. Solo puede delegar en agentes activos y disponibles | `agents/runtime.py` |
| Registro de operaciones | `agent_steps` es de solo inserción: triggers de MySQL impiden borrar filas o cambiar algo que no sea el estado. La tarea, la respuesta, la transcripción y los detalles se cifran con AES-256-GCM y un AAD por ejecución | migración `0004` |
| Informes generados | Del informe solo se guarda la especificación. El PDF se regenera al descargarlo, con los permisos actuales del usuario | `api/routes_agents.py` |
| Privacidad | Las ejecuciones solo las ve quien las lanzó. El administrador ve únicamente metadatos (persona, agente, estado y recuentos), nunca la tarea ni los resultados | `services/agents.py` |
| Proveedor | La interfaz de agentes es neutral respecto al proveedor (`ToolSpec`, `ToolCall`, `AgentTurn`), así que otro proveedor solo necesita implementar `agent_turn`. Sin credenciales, el error se traduce a "El proveedor de IA no está configurado" | `services/llm.py` |
| Interfaz | Pestaña **Agentes**: *Agentes* (tarjetas y "Encargar tarea"), *Mis tareas* (línea de tiempo con pasos, aprobaciones, subagentes, descarga de informes y Cancelar) y *Aprobaciones*. **Administración › Agentes**: activar, desactivar y configurar los agentes, y actividad reciente con solo metadatos | `frontend/src/pages/Agents.tsx`, `pages/agents/`, `pages/admin/AgentsAdmin.tsx` |

### Pruebas ejecutadas y resultados (22-12-2026)

| Prueba | Resultado |
|---|---|
| `pytest` completo | **104 correctas, 1 omitida** (la prueba con un proveedor de IA real) |
| `tests/test_agents.py` | 21 pruebas con un modelo programado. Cubren el catálogo; que la configuración solo puede restringir; la privacidad y el cifrado; la denegación y el bloqueo; los argumentos inválidos; el acceso a otros usuarios y a datos restringidos; la aprobación, el rechazo, la cancelación y la caducidad; la revocación de permisos en curso; la desactivación; los límites; los fallos del proveedor; la falta de credenciales; la delegación de solo lectura; los informes con permisos actuales; el registro de solo inserción; y la recuperación tras un reinicio |
| E2E de la fase 5 a través del proxy de Vite y Chrome sin interfaz (API e interfaz en modo claro y oscuro) | **27/27**. Aprobar desde la interfaz ejecuta la escritura exactamente una vez. La actividad del administrador no muestra el texto de las tareas |
| E2E de las fases 1, 2–3 y 4 (regresión) | **36/36**, **19/19** y **15/15** |
| `bandit -r app` | Sin hallazgos |
| `tsc -b && vite build`; `oxlint` | Compila; lint sin errores (solo avisos) |

### Incidentes y correcciones

- **Lectura obsoleta por REPEATABLE READ.** Con permisos revocados durante la ejecución, el agente seguía viendo el estado anterior. Ahora se confirma la transacción antes de recargar permisos y antes de comprobar la cancelación.
- **Error sin credenciales.** Sin credenciales, el SDK de Anthropic lanza `TypeError` antes de conectarse, y acababa como error interno. Ahora se traduce a `ai_not_configured` tanto en el chat como en los agentes. Este fallo afectaba también al chat de las fases 2 y 3.
- Durante el desarrollo se eliminaron un estado global no seguro entre hilos y un `rollback` que podía perder los registros de consumo.

### Decisiones

- **Los agentes se definen en código y la organización solo puede restringirlos.** Ninguna configuración ni ningún modelo puede ampliar herramientas o límites.
- **Los permisos son siempre los del usuario y se comprueban en cada llamada.** No existen cuentas de servicio para agentes ni privilegios propios del supervisor.
- **Toda escritura necesita aprobación explícita** del usuario que encargó la tarea, sobre los argumentos exactos.
- **Los subagentes son de solo lectura** y tienen un único nivel de delegación.
- Se consulta el estado cada 1,5 s (*polling*) en lugar de usar SSE. Es más simple, y los pasos de un agente duran segundos.
- Las ejecuciones son privadas de quien las lanza; el administrador solo ve metadatos.

### Riesgos pendientes

| Riesgo | Mitigación prevista |
|---|---|
| No se ha probado con un modelo real: hoy, sin proveedor, toda ejecución termina con "El proveedor de IA no está configurado" | Prueba real cuando el usuario entregue la configuración del proveedor al final del proyecto |
| La inyección de instrucciones mediante documentos o datos está mitigada por la arquitectura, no eliminada: un documento malicioso podría sesgar una respuesta | Las herramientas son de solo lectura y limitadas a los permisos del usuario, toda escritura requiere aprobación, el modelo ve los resultados como datos y el usuario ve cada paso. Revisar con pruebas adversariales con el modelo real |
| Los resultados de las herramientas se envían al proveedor de IA | Solo si la organización lo autorizó, solo hasta la clasificación permitida ("restringido" nunca) y tras redactar con DLP |
| El ejecutor y los límites por usuario viven en memoria (un solo proceso): un reinicio interrumpe las ejecuciones en curso | Al arrancar, las ejecuciones en curso se marcan como interrumpidas. Pendiente: una cola persistente si se despliega en varios procesos |
| Quien aprueba es el mismo usuario que encargó la tarea, no una segunda persona | Suficiente para las escrituras actuales (análisis e indicadores propios). Valorar doble aprobación para operaciones críticas futuras |

### Limitaciones conocidas

- El agente de reuniones se habilitará en la fase 6.
- Los pasos se ven al consultarse el estado, sin transmisión token a token.
- No hay agentes que envíen comunicaciones externas ni creen tareas fuera de la plataforma.

## Fase 6: Meeting Intelligence (estado: implementada y verificada; análisis con IA pendiente del proveedor; conectores en la fase 7)

### Implementado

| Área | Qué hay | Dónde |
|---|---|---|
| Modalidades | Reunión presencial con el micrófono del navegador, grabación subida (audio o video) y transcripción importada (VTT, SRT, TXT, DOCX de Teams, Zoom, Meet u otras). «Conectar reunión virtual» explica que los conectores aún no están disponibles y ofrece importar | `services/meetings.py`, `meetings/transcripts.py`, `pages/meetings/NewMeetingDialog.tsx` |
| Transcripción local | faster-whisper (modelo «small», CPU, int8) cargado solo desde disco, sin telemetría. Se instala una vez con `python -m app.cli stt-download`. El audio no sale del servidor | `meetings/stt.py` |
| Decodificación aislada | Subproceso `python -I` con argumentos fijos y el archivo por la entrada estándar; límites de duración (política) y de tiempo (900 s). Se escribió propio porque `faster_whisper.decode_audio` no funciona con PyAV 19 | `meetings/decoder.py` |
| Captura presencial | AudioWorklet → PCM 16 kHz → WAV cada 15 s, enviados en orden con reintentos; el servidor exige WAV estricto, orden de fragmentos y duración máxima. Indicador visible «Grabando: el micrófono de este equipo está activo», nivel de audio, pausar, reanudar y detener. Al pausar o detener se envía primero el audio pendiente | `pages/meetings/recorder.ts`, `public/capture-worklet.js` |
| Consentimiento | Tres alcances (grabar, transcribir, analizar con IA), método, nota, quién y cuándo, versión del aviso. Sin el alcance necesario: 409 auditado. Solo inserción mediante triggers de MySQL | migración `0005` |
| Acceso y privacidad | Responsable + personas con acceso de lectura o edición; el resto (incluidos administradores y otras organizaciones) recibe 404. El administrador ve solo metadatos y puede eliminar sin ver el contenido. Título, transcripción, hablantes, elementos, archivos e informes cifrados con AES-256-GCM y AAD por reunión. Reproducción y descarga auditadas | `services/meetings.py` |
| Hablantes | Sin identificación biométrica: «Hablante no identificado» salvo que la transcripción importada traiga el nombre. Renombrado manual y corrección de texto conservando el original | `services/meetings.py` |
| Elementos | Temas, decisiones (acordada, propuesta, pendiente), compromisos (responsable, fecha, estado, vencido), riesgos y preguntas, con evidencia (fragmentos y minuto). El responsable interno con acceso de lectura solo puede cambiar el estado de su compromiso | `services/meetings.py` |
| Análisis con IA | Salida JSON con esquema cerrado. Se descarta todo lo que no cite una frase literal de la reunión; un responsable solo se conserva si su nombre aparece en lo citado; una fecha solo si se dijo. Todo queda «propuesto» hasta que una persona lo confirme; nunca sobrescribe texto escrito por una persona. Transcripción redactada (DLP) y enviada como dato | `meetings/analysis.py`, `services/llm.py` |
| Informes | 9 formatos (minuta, ejecutivo, detallado, acta, compromisos, decisiones, riesgos, dirección, departamento) como instantánea cifrada; exportación a PDF, DOCX y XLSX (con neutralización de fórmulas) y plantilla corporativa (encabezado, pie, color) | `meetings/reports.py` |
| Seguimiento e historial | Compromisos abiertos, vencidos y míos; búsqueda de acuerdos anteriores; comparación con la reunión anterior de la serie; compromisos recurrentes; panel con próximas, recientes, en proceso, por vencer, propuestas por confirmar e informes | `services/meetings.py`, `pages/Meetings.tsx` |
| Chat de la reunión | Conversación propia por reunión, con la transcripción relevante (minutos), los elementos, la reunión anterior y los documentos vinculados que la persona puede ver. No se mezcla con el asistente general | `meetings/chat.py` |
| Agente «reuniones» | Habilitado, con `buscar_en_reuniones`, `listar_compromisos` y `buscar_documentos` (solo lectura). Solo usa reuniones con clasificación permitida y consentimiento de IA | `agents/tools.py`, `agents/catalog.py` |
| Conservación | Cinco plazos separados, aplicados al arrancar, cada hora y por CLI (`apply-retention`), auditados como acción del sistema. Opción de no conservar grabaciones | `services/meetings.py`, `main.py`, `cli.py` |
| Interfaz | **Reuniones**: Panel, Reuniones (con búsqueda), Seguimiento, Informes; detalle con Resumen, Transcripción (reproductor), Sala, Informes, Preguntar y Privacidad y acceso. **Administración › Reuniones**: motor de transcripción, conservación, plantilla y actividad con solo metadatos | `frontend/src/pages/Meetings.tsx`, `pages/meetings/`, `pages/admin/MeetingsAdmin.tsx` |

### Pruebas ejecutadas y resultados (22-12-2026)

| Prueba | Resultado |
|---|---|
| `pytest` completo | **124 correctas, 1 omitida** (la prueba con un proveedor de IA real); la prueba de transcripción real con el modelo local se ejecutó y pasó |
| `tests/test_meetings.py` | 20 pruebas: privacidad y aislamiento, consentimiento y su inmutabilidad, importación VTT/SRT/TXT de Teams, correcciones, grabación con decodificador real, reintento, captura en vivo, no conservar audio, puertas de la IA, validación de evidencia (citas inventadas, segmentos ajenos, responsables y fechas sin respaldo), salidas inválidas o rechazadas, informes y exportaciones, seguimiento y comparación, chat, agente, eliminación, conservación, límites de subida y **transcripción real con el modelo local** sobre voz sintetizada por Windows |
| E2E de la fase 6 (proxy de Vite + Chrome sin interfaz con micrófono simulado) | **61/61**. Transcripción real de 37 s de audio en 11–16 s en CPU; reconoce «presupuesto» y «proveedor». La sala sigue grabando al cambiar de pestaña. Interfaz en modo claro y oscuro |
| E2E de las fases 1, 2–3, 4 y 5 (regresión) | **36/36**, **19/19**, **15/15** y **27/27** |
| `bandit -r app`; `pip-audit` | Sin hallazgos; sin vulnerabilidades conocidas (1 excepción ya documentada de Pillow) |
| `tsc -b && vite build`; `oxlint` | Compila; lint sin errores (solo avisos) |

### Incidentes y correcciones

- **Estado atascado en «Procesando».** Al terminar una transcripción, el recuento de trabajos pendientes incluía el propio trabajo porque su nuevo estado no se había enviado a la base de datos. Se detectó con las pruebas; ahora se hace `flush` antes de contar.
- **Lectura obsoleta tras un trabajo (REPEATABLE READ).** La respuesta de la API podía mostrar el estado anterior; ahora se confirma la transacción antes de releer.
- **Cambio de pestaña durante la captura.** La pestaña inicial se recalculaba y, al llegar el primer fragmento transcrito, la vista saltaba de «Sala» a «Resumen» y apagaba el micrófono. Ahora la pestaña inicial se fija una vez y la sala permanece montada. Se añadió una prueba E2E.
- `faster_whisper.decode_audio` falla con PyAV 19; se sustituyó por el decodificador propio aislado.

### Decisiones

- **Transcripción local** (no en la nube): el audio de las reuniones no se envía a terceros. Velocidad medida en el equipo actual: unas 0,3–0,4 veces la duración del audio.
- **Sin diarización ni biometría de voz.** Los nombres vienen de la transcripción importada o de una corrección manual.
- **La IA solo propone**, con evidencia verificable; una persona confirma. Los informes separan hechos confirmados, propuestas e interpretaciones.
- **Consentimiento por alcance**, declarado por el responsable y no modificable.
- **Conectores con Teams, Meet y Zoom no implementados**: son de la fase 7 y no se declaran disponibles sin pruebas reales con mecanismos oficiales.
- El servidor sigue enviando `Permissions-Policy: microphone=()` en las respuestas de la API; la página la sirve el frontend, que sí puede pedir el micrófono.

### Riesgos pendientes

| Riesgo | Mitigación prevista |
|---|---|
| El análisis con IA y el chat de la reunión no se han probado con un modelo real | Prueba real cuando se configure el proveedor al final del proyecto |
| El consentimiento lo declara el responsable; no se recoge de cada participante | Queda registrado a su nombre y es inmutable. Valorar un aviso por participante en fases posteriores |
| Precisión de la transcripción (ruido, acentos, varias voces a la vez) | Corrección manual con el original conservado; el análisis solo usa citas literales |
| La cola de trabajos vive en memoria (un proceso); el audio no conservado se pierde si el servidor se reinicia a mitad | Al arrancar, los trabajos en curso se marcan como interrumpidos y se pueden reintentar si hay grabación. Pendiente: cola persistente para varios procesos |
| La búsqueda y la comparación descifran en memoria; con miles de reuniones será lenta | Índice cifrado o búsqueda por servidor dedicado si crece el volumen |
| La captura depende de que la pestaña siga abierta | Si se cierra, la sala lo indica y permite continuar, pausar o detener |

### Limitaciones conocidas

- Transcripción solo en CPU: una reunión de 1 hora tarda unos 20–25 minutos.
- La captura presencial usa un micrófono por reunión.
- Los temas solo se detectan automáticamente con el proveedor de IA; hasta entonces se registran a mano.

## Fase 7: Integraciones de reuniones (estado: implementada; **sin probar con cuentas reales** de Teams, Meet ni Zoom; tiempo real no implementado)

### Implementado

| Área | Qué hay | Dónde |
|---|---|---|
| Arquitectura de conectores | Contrato `MeetingConnector` (capacidades declaradas, autorización, refresco, revocación, cuenta, reuniones, archivos, descarga) y registro de adaptadores. El resto del sistema solo conoce el contrato | `connectors/base.py`, `connectors/__init__.py` |
| Microsoft Teams | Microsoft Graph v1.0 con permisos delegados: calendario (solo reuniones de Teams), reunión por `JoinWebUrl`, transcripciones (VTT; si el inquilino desactiva la atribución de hablantes, formato sin nombres) y grabaciones (opcionales) | `connectors/teams.py` |
| Google Meet | Meet REST API v2: registros de conferencia, transcripciones, entradas y participantes (nombres). Las entradas se convierten a WebVTT sin añadir contenido y sin permitir que el texto hablado inyecte sintaxis. Grabaciones no ofrecidas (exigirían el permiso restringido de Drive) | `connectors/meet.py` |
| Zoom | REST v2: grabaciones en la nube del usuario (ventanas de 30 días), transcripción de audio (VTT) y audio M4A (opcional). La lista de archivos se vuelve a pedir antes de descargar; solo se descarga de dominios zoom.us | `connectors/zoom.py` |
| Configuración por organización | Permiso nuevo `integrations:manage` (propietario y administrador). Client ID, secreto cifrado de solo escritura e inquilino (Teams). Cambiar la aplicación desconecta a todos; activar exige configuración completa. Importar grabaciones está desactivado por defecto | `services/connectors.py`, `routes_connectors.py`, migración `0006` |
| Autorización por persona | Código + PKCE S256; `state` de 32 bytes guardado como hash, 10 minutos, un solo uso y atado a persona, organización y sesión. La plataforma vuelve a una página web (`/integraciones/callback`) que entrega código y estado al servidor y limpia la dirección. Tokens cifrados con AAD por conexión; refresco automático y rotación; si el refresco se rechaza, la conexión pasa a «expirada» | `services/connectors.py`, `pages/ConnectorCallback.tsx` |
| Importación | Crea una reunión propia (virtual, con plataforma) con la declaración de consentimiento que cubra lo importado y reutiliza el flujo de la fase 6 (importar transcripción o transcribir grabación localmente). Opción de pedir el análisis con IA. Duplicados bloqueados por huella (sin guardar identificadores de la plataforma) | `services/connectors.py` |
| Red saliente y errores | Solo HTTPS a los dominios de cada plataforma; redirecciones manuales a dominios permitidos y sin cabecera de autorización si cambia el host; límites de tamaño; errores con códigos estables sin el cuerpo de la plataforma; registros de `httpx` limitados a advertencias; cada fallo auditado | `connectors/http.py` |
| Interfaz | «Conectar reunión virtual» muestra cada plataforma (activada o no, conectada, capacidades, aviso de que no hay prueba real), conecta, elige reunión y archivo, pide el consentimiento e importa; mantiene las importaciones manuales. **Administración › Integraciones**: instrucciones de registro, dirección de retorno, permisos, estado «Sin verificar / Probada», comprobación con la cuenta del administrador | `pages/meetings/ConnectorImport.tsx`, `pages/admin/IntegrationsAdmin.tsx` |

### Pruebas ejecutadas y resultados (22-12-2026)

| Prueba | Resultado |
|---|---|
| `pytest` completo | **136 correctas, 1 omitida** (la prueba con IA real) |
| `tests/test_connectors.py` (red simulada con `httpx.MockTransport` y respuestas con la forma de la documentación oficial) | 12 pruebas: configuración solo para administradores y secreto nunca devuelto ni auditado; PKCE y `state` de un solo uso ligado a la sesión; tokens cifrados en la base de datos; importación de Teams con consentimiento, duplicados y privacidad; Teams sin atribución de hablantes; errores 403/429/503/timeout/red sin filtrar el cuerpo; refresco con rotación y refresco rechazado; desconexión con revocación; invalidación al cambiar la aplicación; Meet con paginación y nombres; Zoom con grabación opcional y transcripción local; descargas fuera de zoom.us y redirecciones a la IP de metadatos rechazadas; límite de tamaño; comprobación del administrador. **No son pruebas contra las plataformas** |
| E2E de la fase 7 (proxy de Vite + Chrome sin interfaz) | **53/53**. Incluye una llamada real al endpoint de tokens de cada plataforma con una aplicación no registrada: Microsoft respondió `invalid_grant`, Google `invalid_client` y Zoom `invalid_client`, y CORPUS lo mostró como «La plataforma no aceptó la autorización» sin filtrar la respuesta. Esto prueba el camino de red y el manejo de errores, **no** que la integración funcione |
| E2E de las fases 1, 2–3, 4, 5 y 6 (regresión) | **36/36**, **19/19**, **15/15**, **27/27** y **61/61** |
| `bandit -r app`; `pip-audit` | Sin hallazgos; sin vulnerabilidades conocidas (1 excepción ya documentada de Pillow) |
| `tsc`; `vite build`; `oxlint` | Compila; lint sin errores (solo avisos ya existentes) |

### Incidentes y correcciones

- **URL de plataformas en los registros.** `httpx` registra cada URL en nivel INFO (se vio en las pruebas); esas URL pueden llevar enlaces de reunión o parámetros firmados. Ahora su registrador queda en WARNING.
- Bandit señaló dos `assert` en código de producción y un falso positivo por el nombre `TOKEN`; se sustituyeron por comprobaciones explícitas y se renombró la constante.
- En la regresión, la E2E de la fase 6 falló en el inicio de sesión del navegador después de encadenar todas las suites: era el límite de 20 inicios de sesión por IP cada 5 minutos (comportamiento correcto). Tras reiniciar el servidor de pruebas pasó 61/61.

### Decisiones

- **Solo permisos delegados de lectura**: cada persona autoriza su cuenta y CORPUS ve solo lo que esa cuenta ve. No se usan permisos de aplicación (leerían reuniones de toda la organización).
- **Sin bots ni tiempo real**: Teams exige un bot de medios en Azure con Windows Server; Zoom, Meeting SDK o RTMS con revisión de Zoom y aprobación del anfitrión; Meet, un programa de vista previa. Se procesa lo oficial al terminar la reunión. Para reuniones en las que se participa desde el equipo queda la captura presencial con aviso.
- **Consentimiento propio también al importar**: que la plataforma haya grabado no sustituye el registro de consentimiento de CORPUS.
- **Estado honesto**: «Probada» solo tras una llamada real exitosa (comprobación del administrador o importación). Las pruebas simuladas no cambian ese estado en producción.
- La dirección de retorno se configura con `PUBLIC_APP_URL` (por defecto `http://localhost:5173`).

### Riesgos pendientes

| Riesgo | Mitigación prevista |
|---|---|
| **Ninguna integración se ha probado con cuentas reales** | Registrar una aplicación en cada plataforma (inquilino de Microsoft 365, Google Workspace, cuenta de Zoom de pago), conectar una cuenta de prueba e importar una reunión real. Hasta entonces la interfaz las muestra «Sin verificar» |
| Detalles que la documentación no confirma y solo una prueba real aclara: si el `joinUrl` del calendario coincide con `JoinWebUrl`; si `Calendars.ReadBasic` devuelve los datos de la reunión en línea; formato exacto del texto sin atribución de Teams; nombres de los ámbitos granulares de Zoom y soporte de PKCE; dominios a los que redirigen las descargas de Teams y Zoom | Ajustar los adaptadores tras la primera prueba real; los errores quedan auditados con el código de la plataforma |
| Zoom puede exigir HTTPS en la dirección de retorno fuera de localhost | Publicar CORPUS con HTTPS (fase 8) y actualizar `PUBLIC_APP_URL` |
| Si la sesión de CORPUS vence mientras la persona está en la plataforma, el código se pierde | Vuelve a iniciar la conexión; el `state` caduca a los 10 minutos |
| Microsoft no ofrece revocación del refresh token por API | Se borran los tokens y se indica a la persona que retire el consentimiento en su cuenta |
| El limitador de llamadas a plataformas vive en memoria | Igual que el resto de limitadores: almacenamiento compartido con varias instancias |

### Limitaciones conocidas

- Sin procesamiento en tiempo real ni participación del asistente en la reunión.
- Google Meet: solo transcripciones; Google borra los registros a los 30 días.
- Zoom: solo grabaciones en la nube.
- Teams: la grabación solo la descarga quien organizó la reunión.

## Fase 8: Seguridad avanzada (estado: implementada; **no es una auditoría externa ni una certificación**)

### Implementado

| Área | Qué hay | Dónde |
|---|---|---|
| Respaldos | Copia completa (base de datos con `mysqldump` + archivos cifrados de `storage/` + manifiesto) en un contenedor propio cifrado con AES-256-GCM por bloques (clave `BACKUP_ENCRYPTION_KEY` distinta de la de datos), con suma SHA-256 por entrada, archivo de solo lectura, ficha `.json` y registro en `backup_records` (sin borrado por disparador). Retención configurable y poda. Una copia solo pasa a «verificada» tras **restaurarla** en la base aislada `corpus_ai_restore` y comprobar recuentos, cadena de auditoría, descifrado de archivos y de campos | `app/ops/container.py`, `app/ops/backup.py`, `app/cli.py`, `scripts/backup.ps1`, `scripts/setup-backup.ps1`, migración `0007` |
| Recuperación | `backup-restore` exige la frase `RESTAURAR <base>`, la aplicación detenida, verificación previa y una copia de seguridad del estado actual; conserva el `storage` anterior, aplica migraciones, sincroniza roles y registra el evento | `app/ops/backup.py`, `docs/RESPALDOS.md` |
| Gestión de incidentes | Expedientes numerados por organización con el ciclo de la sección 27 (detección → … → verificación posterior), avance solo hacia delante, cierre que exige causa raíz, medidas correctivas y verificación; notificación registrada; contención (revocar sesiones, suspender miembro, revocar integraciones) auditada; bitácora cifrada y de solo inserción | `services/security.py`, `routes_security.py`, `pages/admin/SecurityAdmin.tsx`, `docs/INCIDENTES.md` |
| Detección | Reglas por hora sobre la auditoría: inicios fallidos repetidos, nueva ubicación, consultas y descargas masivas, exportaciones, cambios de permisos, uso excesivo de herramientas e integraciones, acceso entre organizaciones; sondeo de recursos (403/404 repetidos) desde el middleware. Alertas sin duplicados. Comprobación periódica de la cadena de auditoría (evento crítico si se rompe) | `services/security.py`, `core/middleware.py`, `main.py` |
| Centro de seguridad | Estado, cadena de auditoría, respaldos, retención, sesiones activas, eventos con «Abrir incidente», incidentes. `security:manage` solo para propietario y responsable de seguridad | `pages/admin/SecurityAdmin.tsx` |
| Derechos de los titulares | Descarga de los datos propios (JSON), solicitudes de consulta, corrección, eliminación y revocación con plazos de días hábiles (10 / 15) y cola de atención para `privacy:manage` con respuesta obligatoria | `services/privacy.py`, `pages/Account.tsx`, `pages/admin/PrivacyAdmin.tsx`, `docs/PRIVACIDAD.md` |
| Pruebas de seguridad | Inventario de rutas, matriz de acceso entre organizaciones, entradas hostiles, SQLi, recorrido de rutas, manipulación de JWT, XSS almacenado, escalada de privilegios, miembro suspendido; pruebas adversariales de IA sin modelo real | `tests/test_pentest.py`, `tests/test_ai_adversarial.py`, `docs/SEGURIDAD.md` |

### Pruebas ejecutadas y resultados (22-12-2026)

| Prueba | Resultado |
|---|---|
| `pytest` completo | **395 correctas, 1 omitida** (la prueba con IA real) |
| `tests/test_backup.py` | 12/12: contenedor de varios bloques sin texto plano; manipulación, reordenamiento de bloques, clave equivocada y suma incorrecta rechazados; copia verificada por restauración real y restauración que recupera los datos; copia alterada que falla la verificación y genera un evento; poda que conserva la copia verificada más reciente; restauración rechazada sin la frase o con la aplicación en marcha |
| `tests/test_security_ops.py` | 8/8: ciclo de incidentes con contención y reglas de cierre; permisos y aislamiento; reglas de detección sin duplicados; nueva ubicación y manipulación de sesiones; sondeo de recursos; estado de seguridad y cadena de auditoría; descarga de datos, solicitudes y cola; plazos en días hábiles |
| `tests/test_pentest.py` | 235/235: cada ruta sin sesión → 401 y sin CSRF → 403; matriz entre organizaciones (documentos, conjuntos de datos, reuniones, incidentes, solicitudes, miembros, conversaciones) → 404; entradas hostiles, SQLi, recorrido de rutas, JWT manipulado, XSS almacenado, escalada de privilegios, miembro suspendido |
| `tests/test_ai_adversarial.py` | 4/4 **sin modelo real**: la inyección viaja como dato en bloques de documento; secretos enmascarados; salida hostil del modelo devuelta como texto inerte; los agentes no tienen herramientas de red, código ni SQL |
| Respaldo real con `scripts/backup.ps1` sobre `corpus_ai` | Verificado por restauración en `corpus_ai_restore` (47 tablas) |
| E2E de la fase 8 (proxy de Vite + Chrome sin interfaz) | **51/51**: respaldo por CLI verificado y visible solo como metadatos; incidente completo con contención (la sesión viva del miembro muere); sondeo detectado una vez; descarga de datos propios sin secretos; cola de privacidad aislada; sin sesión/CSRF; organización falsificada ignorada; interfaz en modo claro y oscuro |
| E2E de las fases 1, 2–3, 4, 5, 6 y 7 (regresión) | **36/36**, **19/19**, **15/15**, **27/27**, **61/61** y **53/53** |
| `bandit -r app`; `pip-audit`; escáner de secretos | Sin hallazgos; sin vulnerabilidades conocidas (1 excepción ya documentada de Pillow); sin secretos |
| `tsc`; `vite build`; `oxlint` | Compila; lint sin errores (solo avisos ya existentes) |

### Incidentes y correcciones

- `bandit` señaló el uso de `subprocess` (llamadas a `mysqldump`/`mysql` sin shell y con argumentos fijos), SQL construido con f-string para contar filas (sustituido por `select(func.count()).select_from(table(t))` con nombres validados contra `information_schema`) y un `try/except/continue` genérico (ahora captura solo `InvalidTag`).
- El escáner de secretos daba falsos positivos con marcadores `<...>` y variables `$...` de los scripts; se ajustaron los patrones sin reducir la cobertura.
- Las pruebas de incidentes recibían 403 porque el administrador no tiene `security:manage` (decisión de diseño correcta); las pruebas usan el rol de responsable de seguridad.

### Decisiones

- **Una copia no es válida hasta restaurarse**: la verificación carga la copia en una base aislada con una cuenta propia (`corpus_restore`) y nunca toca la base en uso.
- **Clave de respaldo separada** de las claves de datos: perder una no compromete la otra. Ambas deben guardarse fuera del equipo (ver `docs/RESPALDOS.md`).
- Restaurar es una operación de línea de comandos con la aplicación detenida, no un botón web.
- Las alertas generan eventos; abrir un incidente es una decisión humana.
- La tarea programada diaria (`scripts/register-backup-task.ps1`) se registró con aprobación del usuario (02:30, usuario actual, sin elevación). El primer intento con el modo «sin sesión iniciada» (S4U) falló por falta de privilegios y el script informaba éxito igualmente: se corrigió (error detenido; modo por defecto con sesión iniciada; `-WhenLoggedOff` opcional). La ejecución manual de la tarea produjo una copia verificada.

### Riesgos pendientes

| Riesgo | Mitigación prevista |
|---|---|
| Las copias están en el mismo equipo | Copiar los `.cbk` a un medio externo o a otra máquina; la clave por separado |
| Una copia conserva datos que después se eliminaron por solicitud del titular | Retención limitada de copias (`BACKUP_KEEP_DAYS`, 30 días por defecto); al restaurar, volver a aplicar las eliminaciones registradas |
| La eliminación de datos de los pasos de agentes (`agent_steps`) es de solo inserción y no se borra por persona | Revisar con el área jurídica; seudonimizar en una fase posterior |
| Las pruebas adversariales de IA no usan un modelo real | Repetirlas cuando se configure el proveedor final |
| Falsos positivos de la detección (p. ej., viajes, redes móviles) | Ajustar umbrales con datos reales; la detección solo alerta |
| Los limitadores (incluido el de sondeo) viven en memoria | Almacenamiento compartido si hay varias instancias |
| No hay prueba de penetración externa ni análisis dinámico con herramientas de terceros (p. ej., OWASP ZAP) | Contratar una prueba independiente antes de producción |

### Limitaciones conocidas

- Estas pruebas no demuestran que CORPUS AI sea seguro ni que cumpla la Ley 1581 de 2012; reducen riesgos conocidos y dejan evidencia.
- No hay copias incrementales: cada respaldo es completo.
- La detección se ejecuta cada hora, no en tiempo real (salvo el sondeo de recursos).


---

## Fase 9: Producto completo (estado: implementada y verificada; funciones con IA pendientes del proveedor)

### Implementado

| Área | Qué hay | Dónde |
|---|---|---|
| Bases de conocimiento | Colecciones de documentos por organización (nombre único). Agrupar **no concede acceso**: listas, recuentos, búsquedas y respuestas vuelven a aplicar el filtro de acceso y el techo de clasificación. Crear y editar requiere `documents:manage`; usarlas, `ai:use` | `services/knowledge.py`, `routes_documents.py` (`/api/knowledge-bases`), `pages/documents/Knowledge.tsx`, migración `0008` |
| Comparación de documentos | Diferencia línea a línea del texto extraído (`difflib`), con similitud, líneas agregadas y quitadas y límites de tamaño. Sin IA. Auditada sin contenido | `knowledge.compare`, `GET /api/documents/compare` |
| Asistente | Alcance elegible (todos los documentos, ninguno o una base); hasta 5 adjuntos validados en el backend (visibilidad, clasificación, número); subida de un archivo privado desde el chat; tablas Markdown en las respuestas | `services/chat.py`, `retrieval.py`, `pages/Assistant.tsx`, `components/Markdown.tsx` |
| Exportación de conversaciones | Markdown, Word y PDF con la clasificación más alta de los documentos usados; auditada sin contenido | `services/chat_export.py` |
| Administración | Pestaña Organización (nombre, clasificación propuesta, contacto de privacidad; solo propietario); departamentos con recuento de personas, renombrar y eliminar solo si están vacíos | `routes_admin.py`, `services/organizations.py`, `pages/admin/OrganizationAdmin.tsx`, `pages/Admin.tsx` |
| Centro de informes | Página Informes: indicadores ejecutivos, **informe de riesgos** (indicadores fuera de meta o con anomalías, riesgos confirmados de reuniones visibles, compromisos vencidos), análisis guardados, informes de reuniones e informes de agentes | `services/report_center.py`, `routes_reports.py`, `pages/Reports.tsx` |
| Privacidad | El contacto de privacidad de la organización se muestra en Mi cuenta › Privacidad | `pages/Account.tsx`, `docs/PRIVACIDAD.md` |
| Optimización | Carga diferida de cada página (`React.lazy`): paquete inicial de 581 kB a 284 kB (90 kB comprimido) | `App.tsx`, `layouts/AppLayout.tsx` |
| Documentación | `README.md` con instalación, arranque, manual de uso y manual de administración; sección 11h de la arquitectura | `README.md`, `docs/ARQUITECTURA.md` |

### Pruebas ejecutadas y resultados (22-12-2026)

| Prueba | Resultado |
|---|---|
| `pytest` completo | **425 correctas, 1 omitida** (la prueba con IA real) |
| `tests/test_product.py` | 8/8: bases sin acceso implícito y aisladas; comparación; adjuntos (techo de clasificación → 409, privado ajeno → 404, más de 5 → 422); alcance por base en el chat; exportación md/pdf/docx con etiqueta y auditoría; configuración solo del propietario; departamentos; informe de riesgos solo con hechos confirmados y sin datos de otra organización |
| `tests/test_pentest.py` (ampliada) | **257/257**: el inventario incluye las rutas nuevas (sin sesión → 401, sin CSRF → 403); la matriz entre organizaciones cubre bases y departamentos, y además comparación, búsqueda por base, exportación y adjuntos por parámetro |
| E2E de la fase 9 (proxy de Vite + Chrome sin interfaz) | **78/78**: bases, comparación, adjuntos, exportación, configuración, departamentos, informe de riesgos, auditoría sin contenido, sondeo sin sesión/CSRF; pantallas nuevas en modo claro y oscuro |
| E2E de las fases 1 a 8 (regresión) | **36/36**, **19/19**, **15/15**, **27/27**, **61/61**, **53/53** y **51/51** |
| `bandit -r app` | Sin hallazgos |
| `pip-audit` | 1 vulnerabilidad: Pillow 13.0.0, CVE-2026-137940 (ImageMath, división de `INT32_MIN` entre −1 con un TIFF manipulado). Sin versión corregida publicada. **No alcanzable**: la aplicación no importa Pillow ni usa ImageMath; solo lo usa `fpdf2` para imágenes, y no se insertan imágenes. Se actualizará cuando exista la corrección |
| `tsc`; `vite build`; `oxlint` | Compila; lint sin errores (solo avisos del mismo tipo que los existentes) |

### Incidentes y correcciones

- El E2E inicial suponía que el propietario no ve los documentos privados de otras personas. La política vigente desde la fase 2/3 es que `documents:manage` (propietario y administrador) ve todos los documentos de la organización. La prueba se corrigió para verificar la regla real: agrupar un documento privado en una base no lo expone a nadie más (el miembro sigue sin verlo en recuentos ni búsquedas), y un miembro no puede comparar ni adjuntar el privado de otra persona.
- En la prueba de riesgos, la fila de auditoría se tomaba de la otra organización; se filtró por organización.

### Decisiones

- **Las bases de conocimiento nunca conceden acceso**; son solo una forma de agrupar.
- **La comparación es textual y sin IA**: muestra cambios exactos, no interpreta.
- **El informe de riesgos solo incluye hechos ya registrados**: riesgos de reuniones confirmados por una persona, indicadores que no cumplen su meta y compromisos vencidos. No genera riesgos.
- Se mantiene la navegación superior del diseño Pulso en lugar de una barra lateral.
- No se implementan roles personalizados: los cuatro roles del sistema cubren los casos del plan y reducen el riesgo de configuraciones con privilegios excesivos.
- No se implementa búsqueda semántica (embeddings): exigiría enviar todo el corpus a un proveedor o instalar un modelo local; se evaluará con el proveedor definitivo.
- Las tablas y los gráficos generados por el asistente dependen del proveedor de IA; el visor ya muestra tablas Markdown.

### Riesgos pendientes

| Riesgo | Mitigación prevista |
|---|---|
| Pillow CVE-2026-137940 sin corrección publicada | No alcanzable hoy; actualizar en cuanto se publique la versión corregida y repetir `pip-audit` |
| El propietario y el administrador ven documentos privados de toda la organización (política desde la fase 2/3) | Informarlo en la política de tratamiento; valorar con la organización si los privados deben excluirse también para `documents:manage` |
| Las funciones con IA (chat, agentes, análisis de reuniones) no se han probado con un modelo real | Prueba completa cuando el usuario entregue la configuración del proveedor |
| Integraciones de reuniones sin prueba con cuentas reales | Registrar aplicaciones de prueba en Teams, Meet y Zoom |
| Sin auditoría ni prueba de penetración externas | Contratarlas antes de producción |

### Limitaciones conocidas

- Búsqueda de texto completo (FULLTEXT de MySQL), sin búsqueda semántica.
- Las notificaciones son avisos dentro de la aplicación; no hay correo ni notificaciones push.
- El nombre del perfil no lo edita la propia persona: lo cambia un administrador (decisión de diseño desde la fase 1).
- CORPUS AI no está certificado ni auditado externamente, y estas funciones no implican cumplimiento de la Ley 1581 de 2012 sin una evaluación jurídica.
