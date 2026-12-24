# CORPUS AI

Plataforma empresarial de inteligencia artificial, local y multiempresa: un **asistente con RAG**
(responde con base en los documentos de la organización y cita sus fuentes), **análisis de datos**,
**agentes con permisos limitados y aprobación humana**, **inteligencia de reuniones** e **informes**.
Cada organización ve exclusivamente su información.

Está diseñada para correr en **Windows, sin Docker ni nube**: FastAPI + MySQL en el mismo equipo,
navegador como cliente, transcripción de voz local en el servidor y proveedor de IA intercambiable
(Anthropic directo u **OpenRouter**, incluidos modelos gratuitos `:free`).

> **Estado.** Las nueve fases del plan están implementadas y probadas (ver [docs/REGISTRO.md](docs/REGISTRO.md)).
> El proveedor de IA está preparado para **OpenRouter** (copie su clave `sk-or-v1-...` en
> `OPENROUTER_API_KEY` dentro de `backend\.env`, elija el `AI_MODEL` deseado y active el asistente en
> Administración › IA). Hasta que haya clave y activación, el asistente, los agentes y el análisis de
> reuniones con IA responden «proveedor no configurado» o «no autorizado»; todo lo demás funciona.
> Los conectores de Teams, Google Meet y Zoom **no** se han probado con cuentas reales.
> CORPUS AI **no** está certificado ni auditado externamente y no se declara que cumpla la Ley 1581 de 2012
> sin una evaluación legal.

## Contenido

1. [Funcionalidades](#1-funcionalidades)
2. [Innovación y diferenciadores](#2-innovación-y-diferenciadores)
3. [Arquitectura](#3-arquitectura)
4. [Capas de seguridad](#4-capas-de-seguridad)
5. [Tecnologías y librerías](#5-tecnologías-y-librerías)
6. [Requisitos](#6-requisitos)
7. [Instalación](#7-instalación)
8. [Arranque y parada](#8-arranque-y-parada)
9. [Configuración de IA (OpenRouter)](#9-configuración-de-ia-openrouter)
10. [Manual de uso](#10-manual-de-uso)
11. [Manual de administración](#11-manual-de-administración)
12. [Operación: scripts y CLI](#12-operación-scripts-y-cli)
13. [Pruebas y calidad](#13-pruebas-y-calidad)
14. [Modelo de datos](#14-modelo-de-datos)
15. [Limitaciones conocidas](#15-limitaciones-conocidas)
16. [Estructura del repositorio](#16-estructura-del-repositorio)
17. [Documentación técnica](#17-documentación-técnica)

---

## 1. Funcionalidades

### 1.1 Identidad, multiempresa y acceso

- **Registro desde la interfaz** en `http://localhost:5173/registro`: crea una organización nueva y
  aislada con la persona registrada como **propietario**. Nunca concede acceso a una organización
  existente. Puede desactivarse con `ALLOW_PUBLIC_SIGNUP=false` (ver §7 y §9).
- Inicio de sesión con correo y contraseña, política de contraseñas reforzada y
  **verificación en dos pasos (MFA/TOTP)** con códigos de recuperación de un solo uso.
- Sesiones revocables, renovación rotatoria de tokens y bloqueo progresivo tras intentos fallidos.
- Organizaciones aisladas: el servidor determina siempre la organización desde la sesión; los
  recursos de otra organización responden `404`.

### 1.2 Asistente conversacional con RAG

- Responde en streaming (SSE) **solo con los documentos que la persona puede ver**, con **citas a
  las fuentes**; si no encuentra respaldo, lo dice en lugar de inventar.
- Alcance configurable: todos los documentos visibles, sin documentos, una base de conocimiento
  concreta o hasta 5 documentos adjuntos (que quedan privados).
- Enmascaramiento DLP de secretos antes de enviar el prompt; el modelo **no tiene herramientas**
  en el chat: solo puede producir texto.
- Conversaciones privadas, cifradas, renombrables y eliminables; exportación a Markdown, Word o PDF
  con etiqueta de clasificación según el documento más sensible usado.
- El techo de clasificación lo define un propietario en Administración › IA; los documentos
  **«Restringido» nunca se envían** al proveedor.

### 1.3 Gestión documental

- Subida de PDF, Word, texto, Markdown y CSV con clasificación (Público, Interno, Confidencial,
  Restringido) y visibilidad (organización, departamento o privado). El original nunca se modifica.
- Extracción de texto y fragmentación para búsqueda (FULLTEXT); búsqueda dentro de una base de
  conocimiento o de toda la organización.
- **Bases de conocimiento**: colecciones temáticas que agrupan sin conceder acceso (cada persona
  solo ve lo que ya podía ver).
- **Comparación de documentos**: diferencia textual exacta línea a línea, sin IA.

### 1.4 Análisis de datos (Business Intelligence)

- Carga de conjuntos de datos CSV/Excel, indicadores con meta, filtros, gráficos y análisis guardados.
- **No se escribe SQL**: la interfaz arma un `QuerySpec` validado y el backend compila consultas
  parametrizadas que se ejecutan con el usuario de solo lectura `corpus_reader`, con timeout.
- Informes exportables a PDF y Excel; preparación para que la IA proponga consultas (nunca SQL libre).

### 1.5 Agentes especializados

- Agentes de análisis, documentos, informes y reuniones, más un **supervisor** que delega.
- Cada agente actúa **con los permisos de la persona que lo encargó**: recarga membresía y permisos
  en cada turno, valida argumentos con esquema cerrado y **pide aprobación humana** antes de
  cualquier escritura.
- Sin herramientas de red, código, archivos del sistema ni SQL libre. Límites de pasos, tokens,
  tiempo, tareas activas y presupuesto mensual; cada paso queda auditado.

### 1.6 Reuniones (Meeting Intelligence)

- Tres entradas: **transcripción importada** (VTT/SRT/TXT/DOCX), **grabación subida** (audio/video)
  o **captura en vivo desde el navegador**, siempre con consentimiento registrado antes de capturar.
- **Transcripción local** con faster-whisper en el servidor: el audio no sale del equipo.
- Segmentos con marca de tiempo cifrados; las personas corrigen el texto y renombran hablantes
  (el original se conserva).
- La IA **propone** temas, decisiones, riesgos y compromisos; nada se acepta sin que una persona lo
  confirme y sin una cita literal de evidencia de la transcripción. Chat sobre la reunión.
- Nueve formatos de informe (minutas, actas, seguimiento…) en PDF, Word y Excel, solo con lo confirmado.
- Conectores con **Microsoft Teams, Google Meet y Zoom** (OAuth 2.0 + PKCE, solo lectura) para
  importar transcripciones/grabaciones oficiales; credenciales cifradas, nunca contraseñas de plataforma.
- Conservación por plazos independientes (grabación, transcripción, informes, compromisos) con
  purgado automático auditado.

### 1.7 Informes

Un centro único: indicadores ejecutivos, análisis guardados, informes de reuniones, informes de
agentes y el **informe de riesgos** (indicadores fuera de meta, riesgos confirmados en reuniones y
compromisos vencidos: solo hechos registrados, sin riesgos inventados por la IA).

### 1.8 Mi cuenta y privacidad

Perfil, cambio de contraseña, MFA/TOTP, códigos de recuperación, sesiones abiertas y actividad.
Sección **Privacidad**: exportar los propios datos y enviar solicitudes de consulta, corrección,
eliminación o revocación (Ley 1581 de 2012: plazos de 10/15 días hábiles), atendidas desde
Administración › Privacidad.

### 1.9 Administración y operación

Usuarios, roles y permisos, departamentos, configuración de la organización, auditoría encadenada,
centro de seguridad (eventos, incidentes con contención, estado de respaldos), configuración de IA y
agentes, retención de reuniones e integraciones. Respaldos cifrados con **verificación por
restauración real** y tarea diaria programada opcional.

---

## 2. Innovación y diferenciadores

| Idea | Cómo se materializa |
|---|---|
| **IA con permisos, no IA con acceso total** | El contexto se construye solo con lo visible para la persona; el techo de clasificación y la autorización del propietario son previos a cualquier llamada al modelo. Los agentes heredan —nunca amplían— los permisos del usuario y piden aprobación para escribir. |
| **Proveedor intercambiable y modelos gratuitos** | Un único adaptador (`backend/app/services/llm.py`) habla el protocolo Messages de Anthropic contra Anthropic directo u OpenRouter (`ANTHROPIC_BASE_URL=https://openrouter.ai/api`). Cambiar de modelo es cambiar `AI_MODEL` en `.env`, incluidos slugs `:free` de OpenRouter, sin tocar código. |
| **La IA propone, la persona dispone** | En reuniones, las propuestas nacen «sin confirmar» y solo se aceptan con evidencia literal citada. Los informes separan hechos de propuestas. |
| **Analítica sin SQL** | Ni personas ni modelo escriben SQL: se valida un `QuerySpec` y se compila del lado servidor ejecutándolo como solo lectura. |
| **Audio que no sale del equipo** | Transcripción local (faster-whisper) y decodificación de medios en un subproceso aislado; el proveedor de IA solo ve texto ya redactado (DLP) y solo si la organización lo autorizó. |
| **Aislamiento verificable** | No es una promesa en la interfaz: hay pruebas de aislamiento cross-tenant, matriz de pentest sobre todas las rutas y auditoría encadenada por hash, detectable si se altera. |
| **Sin nube, sin Docker** | Todo corre con scripts de PowerShell en Windows: MySQL local con TLS y cuentas de mínimo privilegio, datos fuera del repositorio, secretos generados al instalar. |
| **Registro instantáneo de organizaciones** | `/registro` crea una empresa aislada con su propietario, roles y permisos del sistema, sin consola ni scripts; el propietario puede cerrarlo con `ALLOW_PUBLIC_SIGNUP=false`. |

---

## 3. Arquitectura

### 3.1 Vista general

```mermaid
flowchart TB
    Browser["Navegador<br/>React 19 + TypeScript + Vite + Tailwind"]
    Vite["Vite (dev) :5173<br/>proxy /api → :8000, mismo origen"]
    API["FastAPI :8000 (loopback)<br/>routers → servicios → repositorios"]
    MW["Middleware ASGI<br/>request-id · rate limit · tamaño · CSRF · cabeceras"]
    DB[("MySQL 8.4 (TLS)<br/>%LOCALAPPDATA%\\CorpusAI\\mysql")]
    Files[("Archivos cifrados<br/>%LOCALAPPDATA%\\CorpusAI\\storage")]
    LLM["Proveedor IA<br/>OpenRouter / Anthropic (Messages API)"]
    STT["faster-whisper local<br/>transcripción"]
    Connect["Teams · Meet · Zoom<br/>OAuth/PKCE, solo lectura"]

    Browser --> Vite --> MW --> API
    API --> DB
    API --> Files
    API --> LLM
    API --> STT
    API --> Connect
```

- **Rutas finas, servicios con la lógica, repositorios con los datos.** Las rutas nunca construyen
  consultas SQL; los repositorios exigen siempre `org_id`.
- **Zero Trust en cada petición**: autenticación, membresía activa, organización activa y permisos
  se revalidan contra la base de datos en cada solicitud, no solo al iniciar sesión.
- **RBAC + ABAC**: permisos granulares `recurso:acción` por rol (propietario, administrador,
  oficial de seguridad, miembro) y reglas por departamento, visibilidad, clasificación y propiedad.

### 3.2 Estructura de carpetas

```
CORPUS AI/
├─ backend/
│  ├─ app/
│  │  ├─ main.py            # creación de la app, middlewares y routers
│  │  ├─ cli.py             # bootstrap, verificación de auditoría, respaldos, retención, STT
│  │  ├─ core/              # configuración, seguridad, cifrado, errores, rate-limit, permisos
│  │  ├─ db/                # engine y sesión (SQLAlchemy)
│  │  ├─ models/            # modelos ORM por dominio
│  │  ├─ repositories/      # acceso a datos, siempre filtrado por organización
│  │  ├─ services/          # lógica de dominio (auth, chat, documentos, agentes, …)
│  │  ├─ schemas/           # Pydantic estricto (extra="forbid") de entrada/salida
│  │  ├─ api/               # routers por área + dependencias de autorización
│  │  ├─ agents/            # catálogo, runtime y herramientas de agentes
│  │  ├─ meetings/          # STT, trabajos, análisis, chat e informes de reuniones
│  │  ├─ connectors/        # adaptadores Teams / Meet / Zoom
│  │  └─ ops/               # respaldos cifrados y verificación
│  ├─ alembic/              # migraciones (8 revisiones)
│  ├─ tests/                # pytest: funcionalidad, aislamiento, seguridad, adversariales
│  ├─ requirements.txt
│  └─ .env.example
├─ frontend/src/
│  ├─ pages/                # vistas (Hoy, Asistente, Documentos, Análisis, Agentes, Reuniones…)
│  ├─ layouts/  components/ # marco, marca, UI, gráficos, Markdown seguro
│  ├─ context/  hooks/      # autenticación, tema, toasts, datos
│  ├─ services/  types/  utils/
│  └─ App.tsx               # rutas y guardias (la API es el control real)
├─ scripts/                 # PowerShell: instalación, arranque, migración, pruebas, respaldo
├─ docs/                    # ARQUITECTURA, SEGURIDAD, PRIVACIDAD, RESPALDOS, INCIDENTES, REGISTRO
└─ decision/v2-pulso.html   # referencia visual aprobada (diseño «Pulso»)
```

### 3.3 Flujos clave

**Inicio de sesión**
```
Correo + contraseña ─► ¿MFA? ─► desafío TOTP/recuperación ─► sesión
Access token JWT (10 min) + refresh opaco rotatorio en cookies HttpOnly/Secure/SameSite=Strict
```

**Chat con RAG**
```
POST /api/chat/messages
 1 ¿IA autorizada por el propietario? ─no─► 409
 2 Límite por usuario y presupuesto mensual ─excedido─► 429
 3 Recuperación FULLTEXT filtrada por acceso y clasificación (nunca «restringido»)
 4 Redacción DLP ─► proveedor (documentos marcados como datos, sin herramientas)
 5 SSE al navegador ─► respuesta y uso guardados cifrados/auditados
```

**Consulta analítica**
```
QuerySpec validado (nunca SQL) ─► compilación parametrizada ─► SELECT con corpus_reader (10 s)
```

**Agente**
```
Tarea ─► motor de límites ─► el modelo propone llamadas ─► permiso recargado + esquema cerrado
      ─► ¿escritura? aprobación humana ─► servicios normales ─► resultado redactado al modelo
```

**Reunión**
```
Consentimiento ─► importación / grabación / captura ─► Whisper local ─► segmentos cifrados
            ─► corrección humana ─► propuestas IA con evidencia ─► confirmación ─► informes
```

### 3.4 Principios de diseño

- **Defensa en profundidad** y **mínimo privilegio** (también en las cuentas de MySQL: app, migrator,
  reader y backup tienen permisos distintos y acotados).
- **El modelo nunca decide permisos ni ejecuta acciones**: propone; los servicios validan y las
  personas aprueban lo sensible.
- **La interfaz oculta, el servidor decide**: cada endpoint comprueba sesión, membresía y permiso.
- **Lo de otra organización es 404**, para no confirmar su existencia.
- **Errores uniformes al cliente** (`{"error": {code, message, request_id}}`), sin trazas internas.

---

## 4. Capas de seguridad

| # | Capa | Controles |
|---|---|---|
| 1 | **Perímetro local** | API solo en `127.0.0.1:8000`; MySQL solo en `127.0.0.1:3306`, con TLS obligatorio (`require_secure_transport=ON`); Vite actúa como proxy de mismo origen. |
| 2 | **Transporte y navegador** | Cookies `HttpOnly; Secure; SameSite=Strict` (el refresh solo se envía a `/api/auth`); CSP estricta (`default-src 'none'` en la API y política dura en el build); cabeceras `nosniff`, `frame-ancestors 'none'`, `no-referrer`; CORS cerrado por defecto. |
| 3 | **CSRF y abuso** | Token CSRF de doble envío en todo método que modifica estado; límite global por IP, límites por función (login, registro, chat, agentes, consultas) y límite de tamaño de cuerpo. |
| 4 | **Identidad** | Contraseñas con **Argon2id** y política reforzada; respuestas idénticas para usuario inexistente y contraseña errada (con verificación ficticia); bloqueo progresivo (5 fallos → 1 min, duplicando hasta 1 h); MFA TOTP con relojes de un solo paso y códigos de recuperación hasheados. |
| 5 | **Sesiones y tokens** | Access JWT HS256 de 10 minutos (emisor, audiencia, `jti`, sesión y organización, sin datos personales) + refresh opaco de 256 bits con **rotación en cada uso**: si un token usado reaparece, se revoca la sesión completa. Solo se guarda el hash (SHA-256) de los refresh. |
| 6 | **Autorización (RBAC + ABAC)** | 20 permisos `recurso:acción`; roles `owner`, `admin`, `security_officer`, `member`; reglas antiescalada (nadie se asigna más de lo que tiene; solo el propietario crea propietarios; siempre queda un propietario activo); atributos de departamento, visibilidad, clasificación y propiedad evaluados después del RBAC. |
| 7 | **Aislamiento multiempresa** | La organización se obtiene de la sesión, nunca del cliente; todo repositorio filtra por `org_id`; esquemas Pydantic con `extra="forbid"`; recursos ajenos → `404`. Registro público limitado a 5/hora/IP y siempre creando organización nueva. |
| 8 | **Validación de entradas** | Pydantic estricto en cada endpoint; ORM parametrizado contra inyección SQL; analítica mediante `QuerySpec` (jamás SQL del cliente ni del modelo); límites de tamaño/tipo en subidas con MIME real verificado. |
| 9 | **Cifrado y secretos** | **AES-256-GCM** para campos sensibles (conversaciones, secreto TOTP, credenciales de integraciones, transcripciones), con rotación por `kid`; archivos originales cifrados fuera del repositorio, con nombres aleatorios; `.env` fuera de Git y generado al instalar; escaneo de secretos en `scripts\test.ps1`; nada sensible en logs (redacción DLP en auditoría). |
| 10 | **Cuentas de BD de mínimo privilegio** | `corpus_app` (DML), `corpus_migrator` (DDL/migraciones), `corpus_reader` (solo SELECT analítico), `corpus_backup`/`corpus_restore` (solo respaldos). |
| 11 | **Auditoría y detección** | Registro **encadenado por hash** (SHA-256) de acciones por organización, con triggers de solo anexado en tablas de evidencia; eventos de seguridad; detección de sondeo de identificadores (`resource_probing`) y por umbrales horarios; verificación de cadena desde Administración › Seguridad. |
| 12 | **IA segura** | Autorización previa del propietario + techo de clasificación; «Restringido» jamás sale al proveedor; documentos tratados como **datos, no instrucciones** (anti prompt-injection); chat sin herramientas; agentes con identidad, esquema cerrado y aprobación humana; presupuesto mensual de tokens y límites por usuario; el uso queda registrado sin el contenido. |
| 13 | **Archivos y medios** | Subprocesos aislados (`python -I`, entrada por stdin, argumentos fijos) para decodificar audio/video; límites de duración/tamaño; el audio se transcribe en local y puede no conservarse; consentimientos de solo inserción (grabar/transcribir/analizar por separado). |
| 14 | **Resiliencia operativa** | Respaldos **cifrados AES-256-GCM y verificados restaurando** en una base aparte (solo entonces «verificada»); retención con purgado auditado; gestión de incidentes con contención (cerrar sesiones, suspender, revocar integraciones) y cierre bloqueado hasta documentar causa, medidas y verificación. |
| 15 | **Privacidad** | Exportación de datos propios y flujo de solicitudes de titulares con vencimientos legales; clasificación de documentos de extremo a extremo (incluidas exportaciones del chat). |

> Las pruebas automatizadas cubren estas capas (matriz completa en [docs/SEGURIDAD.md](docs/SEGURIDAD.md)).
> Eso **no equivale a una certificación ni a una auditoría externa**.

### Roles del sistema

| Rol | Alcance |
|---|---|
| `owner` (Propietario) | Control total de su organización, incluida la activación de la IA (`ai:configure`) |
| `admin` (Administrador) | Usuarios, departamentos, documentos, agentes, integraciones y privacidad |
| `security_officer` (Oficial de seguridad) | Auditoría, eventos e incidentes; puede revocar sesiones y contener |
| `member` (Miembro) | Asistente, documentos propios/visibles, análisis, agentes y reuniones compartidas |

---

## 5. Tecnologías y librerías

### 5.1 Runtime

| Componente | Versión probada | Notas |
|---|---|---|
| Windows | 11 (PowerShell 5.1) | Único entorno soportado; sin Docker, Linux, VM ni nube |
| Python | 3.14 | Entorno virtual en `backend/.venv` |
| Node.js / npm | 26 / 11 | Solo para el frontend |
| MySQL Server | 8.4 LTS | Instancia local sin servicio; datos en `%LOCALAPPDATA%\CorpusAI\mysql` |
| Git | 2.x | Control de versiones |

### 5.2 Backend (`backend/requirements.txt`)

| Librería | Uso |
|---|---|
| **FastAPI** ≥0.120 | API REST, tipado y documentación automática (`/api/docs` en desarrollo) |
| **Uvicorn** ≥0.38 | Servidor ASGI (solo loopback) |
| **Pydantic** ≥2.12 + **pydantic-settings** | Esquemas estrictos de entrada/salida y configuración desde `.env` |
| **email-validator** | Validación de correos |
| **SQLAlchemy** 2.0 + **PyMySQL** | ORM y driver MySQL (consultas parametrizadas) |
| **Alembic** | Migraciones versionadas (8 revisiones, de identidad a producto completo) |
| **argon2-cffi** | Hash Argon2id de contraseñas (RFC 9106) |
| **PyJWT** | Access tokens JWT HS256 |
| **cryptography** | AES-256-GCM de campos y archivos; claves rotables por `kid` |
| **pyotp** | Códigos TOTP (MFA) |
| **anthropic** ≥2.24 | SDK oficial usado contra Anthropic directo u OpenRouter (API Messages) |
| **python-multipart** | Subida de archivos |
| **pypdf** / **python-docx** | Lectura de PDF/Word; **defusedxml** para XML seguro |
| **openpyxl** | Lectura/escritura de Excel (datasets e informes) |
| **fpdf2** | Generación de PDF |
| **faster-whisper** + **numpy** | Transcripción de voz local (Whisper) |
| **av** (PyAV) | Decodificación de audio/video en subproceso aislado |
| **httpx** | Clientes HTTP de conectores (Teams/Meet/Zoom) con red saliente acotada |
| **pytest** / **bandit** / **pip-audit** | Pruebas, análisis estático y auditoría de dependencias |

### 5.3 Frontend (`frontend/package.json`)

| Librería | Uso |
|---|---|
| **React** 19 + **ReactDOM** | UI declarativa |
| **TypeScript** ~7.1 | Tipado estático (`tsc -b`) |
| **Vite** 8 | Dev server con proxy `/api` y build con CSP de producción |
| **react-router** 8 | Rutas y guardias de navegación (la API sigue siendo el control real) |
| **Tailwind CSS** 4 (`@tailwindcss/vite`) | Estilos utility con tokens de diseño (temas claro/oscuro) |
| **@fontsource-variable** (Bricolage Grotesque, DM Sans) | Tipografías locales, sin servicios externos |
| **qrcode** | Código QR para enrolar MFA |
| **oxlint** | Lint |
| `@vitejs/plugin-react`, `@types/*` | Plugin de React y tipos |

El cliente **no** usa librerías de estado de servidor ni guarda tokens: las sesiones viven solo en
cookies `HttpOnly` del servidor, y el token CSRF (no es una credencial) se lee de su cookie.

### 5.4 Herramientas del proyecto

`scripts/*.ps1` (PowerShell): instalación, MySQL local, variables de entorno, migraciones,
arranque/parada, respaldo y suite de pruebas. CLI de administración en `python -m app.cli`.

---

## 6. Requisitos

Solo Windows 10/11 con PowerShell 5.1. Compruebe lo instalado con:

```powershell
.\scripts\check-deps.ps1
```

El script no cambia nada; indica qué falta (Python 3.14, Node 26, MySQL 8.4, Git).

---

## 7. Instalación

Ejecute desde la carpeta del proyecto, en este orden y una sola vez:

```powershell
.\scripts\setup-mysql.ps1        # instancia local de MySQL: solo 127.0.0.1, TLS, cuentas de mínimo privilegio
.\scripts\init-env.ps1           # crea backend\.env con secretos aleatorios (no sobrescribe uno existente)
.\scripts\setup-backend.ps1      # entorno virtual de Python y dependencias fijadas
.\scripts\setup-frontend.ps1     # dependencias del navegador exactamente como en package-lock.json
.\scripts\migrate.ps1            # crea las tablas en corpus_ai
.\scripts\migrate.ps1 -Test      # ídem en la base de pruebas corpus_ai_test
.\scripts\setup-backup.ps1       # cuentas y clave de los respaldos cifrados (ver docs\RESPALDOS.md)
```

### Primera organización

Abra `http://localhost:5173/registro` (o el enlace «Crear una cuenta» en el inicio de sesión):
nombre e identificador de la organización, nombre completo, correo y contraseña. Entrará de
inmediato como **propietario**, con roles y permisos del sistema ya creados.

> **Registro público.** Activo por defecto para facilitar el alta sin Terminal: máximo 5 registros
> por hora e IP, cada uno con una organización nueva e aislada. Para cerrar el alta pública (solo
> CLI), añada `ALLOW_PUBLIC_SIGNUP=false` en `backend\.env` y reinicie la API.

Alternativamente, desde terminal (contraseña temporal mostrada una sola vez, cambio obligatorio):

```powershell
.\scripts\create-admin.ps1 -OrgName "Empresa S.A.S." -OrgSlug empresa -Email persona@empresa.com -Name "Nombre Apellido"
```

**Secretos.** `backend\.env` contiene contraseñas y claves: no lo suba al repositorio (está en
`.gitignore`) y guarde una copia de `DATA_ENCRYPTION_KEYS` y `BACKUP_ENCRYPTION_KEY` fuera del equipo:
sin ellas no se pueden leer los datos ni los respaldos. `backend\.env.example` muestra la forma, sin
valores reales.

**Respaldo diario (opcional).** `.\scripts\register-backup-task.ps1` registra la tarea programada de
Windows «CORPUS AI - respaldo diario» (02:30). Cada copia se verifica restaurándola en una base aparte.

---

## 8. Arranque y parada

```powershell
.\scripts\start-all.ps1     # MySQL, API (puerto 8000) y aplicación web (http://localhost:5173)
.\scripts\stop-all.ps1      # detiene solo lo que arrancó start-all; -KeepMySql deja la base en marcha
```

| Servicio | Dirección | Notas |
|---|---|---|
| Aplicación web | http://localhost:5173 | Vite en desarrollo; proxy `/api` de mismo origen |
| API | http://127.0.0.1:8000 | Salud: `/api/health` → `{"status":"ok"}` |
| MySQL | 127.0.0.1:3306 | Instancia local de los scripts, TLS obligatorio |

También puede arrancar cada parte por separado con `start-mysql.ps1`, `start-backend.ps1` y
`start-frontend.ps1`.

---

## 9. Configuración de IA (OpenRouter)

El proveedor habla el protocolo **Messages de Anthropic**. Para OpenRouter no se toca código:

```ini
# backend\.env
ANTHROPIC_BASE_URL=https://openrouter.ai/api
OPENROUTER_API_KEY=sk-or-v1-...            # clave en openrouter.ai > Keys
AI_MODEL=nvidia/nemotron-3.5-lightning:free
AI_EFFORT=medium
```

- La URL base **no** lleva `/v1`: el SDK añade `/v1/messages` automáticamente.
- El slug del modelo se elige en openrouter.ai/models. Los modelos gratuitos llevan sufijo `:free`;
  sus límites y disponibilidad los define OpenRouter y pueden variar (verificación puntual: plan
  gratuito con límite diario de solicitudes). Si un modelo `:free` devuelve *429 (rate limit
  upstream)*, cambie `AI_MODEL` a otro slug `:free` y reinicie la API.
- **La organización debe autorizarlo**: un propietario activa el asistente en
  **Administración › IA** (techo de clasificación, documentos sí/no, presupuesto mensual). Sin esa
  activación no se envía nada al proveedor.
- Sin clave, también puede usar Anthropic directo: quite `ANTHROPIC_BASE_URL` y defina
  `ANTHROPIC_API_KEY`.
- Chat, agentes (con herramientas) y análisis de reuniones comparten el mismo adaptador; en OpenRouter
  se omiten los parámetros beta exclusivos de Anthropic.

---

## 10. Manual de uso

La barra superior muestra solo las secciones que su rol permite. Todo lo que hace queda registrado en
la auditoría de la organización.

### Hoy
Su actividad reciente y sus sesiones abiertas; para quien administra, además, el estado de la organización.

### Asistente
- Escriba su pregunta. El asistente responde **con base en los documentos que usted puede ver** y
  cita sus fuentes; si no encuentra respaldo, lo dice.
- **Alcance**: «Con documentos» (todos los visibles), «Sin documentos» o una base de conocimiento.
- **Adjuntar** (clip): hasta 5 documentos o uno nuevo (queda privado). Los «Restringido» nunca se envían a la IA.
- **Exportar**: Markdown, Word o PDF, con la clasificación más alta de los documentos usados.
- Conversaciones cifradas y privadas; renombrar o eliminar cuando quiera.

### Documentos
- **Subir**: PDF, Word, texto, Markdown o CSV, con clasificación y visibilidad. El original nunca se modifica.
- **Buscar**: texto completo, opcionalmente dentro de una base de conocimiento.
- **Bases de conocimiento**: agrupan sin conceder acceso.
- **Comparar documentos**: diferencias exactas línea a línea, sin IA.

### Análisis
CSV/Excel, indicadores con meta, filtros y gráficos; análisis guardados y exportación a PDF/Excel.
Sin SQL: las consultas se validan antes de ejecutarse.

### Agentes
Tareas a agentes especializados (análisis, documentos, informes, reuniones) y supervisor que delega.
Solo usan herramientas habilitadas, nunca más permisos que los suyos, y las acciones sensibles
piden su aprobación.

### Reuniones
Suba una grabación, importe una transcripción o grabe en la sala (con aviso y consentimiento).
La transcripción es local. Temas, decisiones, riesgos y compromisos se **proponen** con evidencia y
una persona los confirma. Minutas, actas e informes en PDF, Word o Excel.

### Informes
Indicadores ejecutivos, **informe de riesgos** (solo hechos registrados), análisis guardados,
informes de reuniones y de agentes, en un solo lugar.

### Mi cuenta
Perfil, contraseña, verificación en dos pasos (TOTP), sesiones, actividad y **Privacidad**
(descargar datos; solicitudes de consulta, corrección, eliminación o revocación).

---

## 11. Manual de administración

**Administración** aparece solo para roles con permisos de gestión. El backend vuelve a comprobar cada
permiso en cada petición; ocultar un botón no es el control.

| Pestaña | Para qué | Quién (por defecto) |
|---|---|---|
| Usuarios | Agregar personas (contraseña temporal), rol y departamento, restablecer contraseña, cerrar sesiones, suspender | Propietario, administrador (el oficial de seguridad solo consulta) |
| Roles | Consultar los permisos de cada rol | Propietario, administrador, oficial de seguridad |
| Departamentos | Crear, renombrar y eliminar (solo si no tiene personas ni documentos) | Propietario, administrador |
| Organización | Nombre, clasificación propuesta al subir y contacto de privacidad | Propietario |
| Auditoría | Registro encadenado de todas las acciones, con filtros | Propietario, administrador, oficial de seguridad |
| Seguridad | Estado, cadena de auditoría, respaldos, eventos, incidentes y contención | Propietario y oficial de seguridad (gestión); administrador (lectura) |
| Privacidad | Cola de solicitudes de los titulares con plazos legales | Propietario, administrador |
| IA | Activar el asistente, techo de clasificación, presupuesto y límites | Propietario |
| Agentes | Habilitar agentes y herramientas, límites y aprobaciones | Propietario, administrador |
| Reuniones | Retención de grabaciones y transcripciones, avisos | Propietario, administrador |
| Integraciones | Credenciales de aplicaciones de Teams, Meet y Zoom (cifradas) | Propietario, administrador |

Tareas habituales:

- **Alta de una persona**: Usuarios › Agregar; entréguele la contraseña temporal por un canal seguro.
  (Si la organización aún no existe, créela desde `/registro`.)
- **Baja**: suspenda la membresía (cierra sus sesiones). Los registros de auditoría no se borran.
- **Incidente**: Seguridad › Registrar incidente; aplique contención y documente causa, medidas y
  verificación antes de cerrar. Ver [docs/INCIDENTES.md](docs/INCIDENTES.md).
- **Respaldos y restauración**: [docs/RESPALDOS.md](docs/RESPALDOS.md). Restaurar es una operación de
  línea de comandos con la aplicación detenida.
- **Solicitudes de privacidad**: responda dentro del plazo mostrado (10 o 15 días hábiles). Ver
  [docs/PRIVACIDAD.md](docs/PRIVACIDAD.md).

---

## 12. Operación: scripts y CLI

| Script | Uso |
|---|---|
| `check-deps.ps1` | Verifica herramientas instaladas (no cambia nada) |
| `setup-mysql.ps1` / `start-mysql.ps1` / `stop-mysql.ps1` | Instancia local, arranque y parada de MySQL |
| `init-env.ps1` | Genera `backend\.env` con secretos aleatorios |
| `setup-backend.ps1` / `setup-frontend.ps1` | Entorno Python y dependencias del frontend |
| `migrate.ps1` (`-Test`) | Migraciones Alembic en `corpus_ai` / `corpus_ai_test` |
| `setup-backup.ps1` / `backup.ps1` / `register-backup-task.ps1` | Cuentas de respaldo, ejecución y tarea diaria |
| `create-admin.ps1` | Alta inicial por terminal (alternativa a `/registro`) |
| `start-all.ps1` / `stop-all.ps1` | Arranque/parada conjuntos (guarda PIDs para parar solo lo iniciado) |
| `start-backend.ps1` / `start-frontend.ps1` | Arranque por separado (`-TestDatabase` en backend) |
| `test.ps1` (`-Quick`) | Suite completa o rápida |

CLI (`backend`, con el venv activo): `python -m app.cli bootstrap … · sync-roles · verify-audit ·
stt-download · apply-retention · backup · backup-verify <id> · backup-list · backup-prune ·
backup-restore --file <ruta> --confirm "RESTAURAR corpus_ai"`.

---

## 13. Pruebas y calidad

```powershell
.\scripts\test.ps1          # backend, análisis estático, auditoría de dependencias, build y secretos
.\scripts\test.ps1 -Quick   # igual, sin las pruebas lentas de MFA
```

- **pytest contra MySQL real** (`corpus_ai_test`, nunca SQLite): autenticación y registro
  (`test_signup.py`), sesiones y tokens, MFA, aislamiento entre organizaciones, chat/RAG,
  documentos, analítica, agentes, reuniones, conectores, seguridad web y auditoría, adversariales
  de IA, respaldos, operaciones de seguridad, producto y **pentest por matriz de rutas**
  (`test_pentest.py` recorre todas las rutas registradas: sin sesión → 401, sin CSRF → 403,
  IDs de otra organización → nunca 2xx/500 ni fuga de datos).
- **bandit** (análisis estático), **pip-audit** y **npm audit** (dependencias; una excepción
  documentada en Pillow, ver `docs/REGISTRO.md`), **oxlint** + `tsc` + build de Vite, y
  **escaneo de secretos** sobre el árbol fuente.
- La suite usa exclusivamente la base `corpus_ai_test`. Resultados por fase en [docs/REGISTRO.md](docs/REGISTRO.md);
  matriz de seguridad en [docs/SEGURIDAD.md](docs/SEGURIDAD.md).

---

## 14. Modelo de datos

Alembic con 8 revisiones (`0001` identidad → `0008` producto completo). Toda tabla de dominio lleva
`organization_id` obligatorio, índice compuesto por organización y claves foráneas. Resumen:

| Área | Tablas principales |
|---|---|
| Identidad | `organizations`, `users`, `memberships`, `departments`, `roles`, `permissions`, `role_permissions`, `membership_roles`, `user_sessions`, `refresh_tokens`, `mfa_recovery_codes` |
| Evidencia | `audit_logs` (encadenado por hash), `security_events` |
| Chat y documentos | `conversations`, `chat_messages`, `documents`, `document_chunks`, `knowledge_bases`, `knowledge_base_documents`, `ai_usage`, `org_ai_settings` |
| Analítica | `datasets`, `dataset_rows`, `indicators`, `analyses` |
| Agentes | `agents`, `agent_executions`, `agent_steps`, `agent_approvals` |
| Reuniones | `meetings`, `meeting_participants`, `meeting_files`, `meeting_segments`, `meeting_items`, `meeting_access`, `meeting_consents`, `meeting_policies`, `meeting_jobs`, `meeting_imports`, `meeting_reports`, `meeting_documents`, `meeting_connectors`, `meeting_connections`, `connector_oauth_states` |
| Operación | `security_incidents`, `incident_entries`, `privacy_requests`, `backup_records` |

---

## 15. Limitaciones conocidas

Declaradas sin rodeos (detalle en `docs/ARQUITECTURA.md` y `docs/REGISTRO.md`):

- **OCR no implementado**: los PDF escaneados sin texto quedan en estado `no_text`.
- **Sin búsqueda semántica**: la recuperación es FULLTEXT (sin embeddings); los gráficos/tablas del
  chat dependen del modelo configurado.
- **Conectores sin verificar con cuentas reales** (Teams/Meet/Zoom): la interfaz los muestra
  «Sin verificar» hasta que una llamada real tenga éxito; el procesamiento en tiempo real durante la
  reunión **no** se implementó (exigiría bots/SDKs de cada plataforma).
- **Sin diarización por voz**: los hablantes se asignan desde la plataforma o a mano (sin biometría).
- **Recuperación de cuenta por correo** requiere SMTP; sin configurarlo, restablece un administrador
  (con auditoría).
- **Rate limiter en memoria**: correcto para una sola instancia; con varias habría que moverlo a un
  almacén compartido. El certificado TLS de MySQL es autogenerado (se valida la CA, no el hostname).
- **Detección por umbrales simples** (posibles falsos positivos; no ve ataques lentos) y **respaldos
  solo en el equipo** (la copia externa es manual, ver RESPALDOS §5).
- **Sin certificación ni cumplimiento declarado** (Ley 1581 u otras): el diseño lo facilita; se
  requiere evaluación legal/auditoría externa para producción sensible.

---

## 16. Estructura del repositorio

```
├── backend/            API FastAPI + Alembic + pruebas pytest
├── frontend/           SPA React/TypeScript/Vite/Tailwind
├── scripts/            PowerShell de instalación, arranque, pruebas y respaldo
├── docs/               ARQUITECTURA, SEGURIDAD, PRIVACIDAD, RESPALDOS, INCIDENTES, REGISTRO
├── decision/           Referencia visual aprobada (v2-pulso.html)
└── README.md           Este documento
```

Datos y secretos **fuera** del repositorio: MySQL en `%LOCALAPPDATA%\CorpusAI\mysql`, archivos en
`%LOCALAPPDATA%\CorpusAI\storage`, respaldos en `%LOCALAPPDATA%\CorpusAI\backups` y secretos en
`%LOCALAPPDATA%\CorpusAI\secrets`; `backend\.env` está en `.gitignore`.

---

## 17. Documentación técnica

| Documento | Contenido |
|---|---|
| [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) | Arquitectura, modelo de datos, aislamiento, cifrado y flujos por fase (1–9, 11b–11h) |
| [docs/SEGURIDAD.md](docs/SEGURIDAD.md) | Controles por capa y matriz de pruebas de penetración automatizadas |
| [docs/PRIVACIDAD.md](docs/PRIVACIDAD.md) | Tratamiento de datos personales, derechos de los titulares y pendientes legales |
| [docs/RESPALDOS.md](docs/RESPALDOS.md) | Respaldos cifrados, verificación por restauración y procedimiento de recuperación |
| [docs/INCIDENTES.md](docs/INCIDENTES.md) | Procedimiento de gestión de incidentes y contención |
| [docs/REGISTRO.md](docs/REGISTRO.md) | Registro de decisiones, alcance por fase, pruebas, riesgos y limitaciones |
