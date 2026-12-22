# CORPUS AI

Plataforma empresarial de inteligencia artificial: asistente que responde con base en los documentos
de la organización, análisis de datos, agentes con permisos limitados, inteligencia de reuniones e
informes. Es multiempresa: cada organización ve solo su información.

> **Estado.** Las nueve fases del plan están implementadas y probadas (ver [docs/REGISTRO.md](docs/REGISTRO.md)).
> **El proveedor de IA aún no está configurado**: se elegirá al final del proyecto. Hasta entonces, el
> asistente, los agentes y el análisis de reuniones con IA responden «proveedor no configurado»; todo lo
> demás funciona. Los conectores de Teams, Google Meet y Zoom no se han probado con cuentas reales.
> CORPUS AI no está certificado ni auditado externamente y no se declara que cumpla la Ley 1581 de 2012
> sin una evaluación legal.

## Contenido

1. [Requisitos](#1-requisitos)
2. [Instalación](#2-instalación)
3. [Arranque y parada](#3-arranque-y-parada)
4. [Manual de uso](#4-manual-de-uso)
5. [Manual de administración](#5-manual-de-administración)
6. [Pruebas](#6-pruebas)
7. [Documentación técnica](#7-documentación-técnica)

## 1. Requisitos

Solo Windows (10 u 11) con PowerShell 5.1. No se usa Docker, Linux, máquinas virtuales ni nube.

| Herramienta | Versión probada |
|---|---|
| Python | 3.14 |
| Node.js | 26 (con npm) |
| MySQL Server | 8.4 (instalación local; los datos viven en `%LOCALAPPDATA%\CorpusAI\mysql`) |
| Git | 2.x |
| Google Chrome | Solo para las pruebas de extremo a extremo |

Compruebe lo instalado con:

```powershell
.\scripts\check-deps.ps1
```

El script no cambia nada; indica qué falta.

## 2. Instalación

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

Después cree la organización y su propietario, con datos reales:

```powershell
.\scripts\create-admin.ps1 -OrgName "Empresa S.A.S." -OrgSlug empresa -Email persona@empresa.com -Name "Nombre Apellido"
```

La contraseña temporal se muestra una sola vez y debe cambiarse en el primer inicio de sesión.

**Secretos.** `backend\.env` contiene contraseñas y claves: no lo suba al repositorio (está en
`.gitignore`) y guarde una copia de `DATA_ENCRYPTION_KEYS` y `BACKUP_ENCRYPTION_KEY` fuera del equipo:
sin ellas no se pueden leer los datos ni los respaldos. `backend\.env.example` muestra la forma, sin
valores reales.

**Respaldo diario (opcional).** `.\scripts\register-backup-task.ps1` registra la tarea programada de
Windows «CORPUS AI - respaldo diario» (02:30). Cada copia se verifica restaurándola en una base aparte.

## 3. Arranque y parada

```powershell
.\scripts\start-all.ps1     # MySQL, API (puerto 8000) y aplicación web (http://localhost:5173)
.\scripts\stop-all.ps1      # detiene solo lo que arrancó start-all; -KeepMySql deja la base en marcha
```

Abra `http://localhost:5173` e inicie sesión. También puede arrancar cada parte por separado con
`start-mysql.ps1`, `start-backend.ps1` y `start-frontend.ps1`.

## 4. Manual de uso

La barra superior muestra solo las secciones que su rol permite. Todo lo que hace queda registrado en
la auditoría de la organización.

### Hoy
Su actividad reciente y sus sesiones abiertas; para quien administra, además, el estado de la
organización.

### Asistente
- Escriba su pregunta. El asistente responde **con base en los documentos que usted puede ver** y
  cita sus fuentes; si no encuentra respaldo, lo dice.
- **Alcance**: junto al cuadro de texto elija «Con documentos» (todos los que usted puede ver),
  «Sin documentos» o una base de conocimiento concreta.
- **Adjuntar** (clip): elija hasta 5 documentos o suba uno nuevo (queda privado). Los documentos
  «Restringido» nunca se envían a la IA.
- **Exportar**: descargue la conversación en Markdown, Word o PDF; el archivo lleva la clasificación
  más alta de los documentos usados.
- Las conversaciones se guardan cifradas y solo usted las ve. Puede renombrarlas o eliminarlas.

### Documentos
- **Subir**: PDF, Word, texto, Markdown o CSV. Elija clasificación (Público, Interno, Confidencial,
  Restringido) y visibilidad (toda la organización, un departamento o privado). El original nunca se
  modifica.
- **Buscar**: búsqueda de texto completo, opcionalmente dentro de una base de conocimiento.
- **Bases de conocimiento**: colecciones temáticas (p. ej., «Compras»). Agrupar no da acceso: cada
  persona solo ve, dentro de una base, los documentos que ya podía ver.
- **Comparar documentos**: elija dos versiones y vea qué líneas se agregaron o quitaron. Es una
  comparación textual exacta, sin IA.

### Análisis
Cargue conjuntos de datos (CSV o Excel), defina indicadores con meta, explore con filtros y gráficos,
guarde análisis y expórtelos en PDF o Excel. No se escribe SQL: las consultas se validan antes de
ejecutarse.

### Agentes
Pida tareas a agentes especializados (análisis, documentos, informes). Cada agente solo usa las
herramientas que la organización habilitó y nunca más permisos que los suyos; las acciones sensibles
piden su aprobación.

### Reuniones
Suba una grabación o grabe en la sala con aviso a los asistentes. La transcripción se hace en este
equipo. Temas, decisiones, riesgos y compromisos se **proponen** y una persona los confirma; nada se
atribuye sin evidencia. Genere minutas, actas e informes en PDF, Word o Excel.

### Informes
Un solo lugar para descargar: indicadores ejecutivos, **informe de riesgos** (indicadores fuera de
meta, riesgos confirmados en reuniones y compromisos vencidos; solo hechos registrados), análisis
guardados, informes de reuniones y los preparados por sus agentes.

### Mi cuenta
Datos del perfil, cambio de contraseña, verificación en dos pasos (TOTP), sesiones abiertas, su
actividad reciente y la sección **Privacidad**: descargar sus datos, enviar solicitudes de consulta,
corrección, eliminación o revocación, y el contacto de privacidad de su organización.

## 5. Manual de administración

**Administración** aparece solo para roles con permisos de gestión. El backend vuelve a comprobar cada
permiso en cada petición; ocultar un botón no es el control.

| Pestaña | Para qué | Quién (por defecto) |
|---|---|---|
| Usuarios | Agregar personas (contraseña temporal), cambiar rol y departamento, restablecer contraseña, cerrar sesiones, suspender | Propietario, administrador (el oficial de seguridad solo consulta) |
| Roles | Consultar los permisos de cada rol | Propietario, administrador, oficial de seguridad |
| Departamentos | Crear, renombrar y eliminar (solo si no tiene personas ni documentos) | Propietario, administrador |
| Organización | Nombre, clasificación propuesta al subir documentos y contacto de privacidad | Propietario |
| Auditoría | Registro encadenado de todas las acciones, con filtros | Propietario, administrador, oficial de seguridad |
| Seguridad | Estado, cadena de auditoría, respaldos, eventos, incidentes y contención | Propietario y oficial de seguridad (gestión); administrador (lectura) |
| Privacidad | Cola de solicitudes de los titulares con plazos legales | Propietario, administrador |
| IA | Activar el asistente, techo de clasificación, presupuesto y límites | Propietario |
| Agentes | Habilitar agentes y herramientas, límites y aprobaciones | Propietario, administrador |
| Reuniones | Retención de grabaciones y transcripciones, avisos | Propietario, administrador |
| Integraciones | Credenciales de aplicaciones de Teams, Meet y Zoom (cifradas) | Propietario, administrador |

Tareas habituales:

- **Alta de una persona**: Usuarios › Agregar; entréguele la contraseña temporal por un canal seguro.
- **Baja**: suspenda la membresía (cierra sus sesiones). Los registros de auditoría no se borran.
- **Incidente**: Seguridad › Registrar incidente; aplique contención (cerrar sesiones, suspender,
  revocar integraciones) y documente causa, medidas y verificación antes de cerrar. Ver
  [docs/INCIDENTES.md](docs/INCIDENTES.md).
- **Respaldos y restauración**: [docs/RESPALDOS.md](docs/RESPALDOS.md). Restaurar es una operación de
  línea de comandos con la aplicación detenida.
- **Solicitudes de privacidad**: responda dentro del plazo mostrado (10 o 15 días hábiles). Ver
  [docs/PRIVACIDAD.md](docs/PRIVACIDAD.md).

## 6. Pruebas

```powershell
.\scripts\test.ps1          # pruebas del backend, análisis estático, auditoría de dependencias, compilación y búsqueda de secretos
.\scripts\test.ps1 -Quick   # igual, sin las pruebas lentas de MFA
```

Las pruebas usan solo la base `corpus_ai_test`. Los resultados de cada fase están en
[docs/REGISTRO.md](docs/REGISTRO.md).

## 7. Documentación técnica

| Documento | Contenido |
|---|---|
| [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) | Arquitectura, modelo de datos, aislamiento, cifrado y flujos por fase |
| [docs/SEGURIDAD.md](docs/SEGURIDAD.md) | Controles y matriz de pruebas de seguridad |
| [docs/PRIVACIDAD.md](docs/PRIVACIDAD.md) | Tratamiento de datos personales, derechos y pendientes legales |
| [docs/RESPALDOS.md](docs/RESPALDOS.md) | Respaldos cifrados, verificación y restauración |
| [docs/INCIDENTES.md](docs/INCIDENTES.md) | Procedimiento de gestión de incidentes |
| [docs/REGISTRO.md](docs/REGISTRO.md) | Registro de decisiones, pruebas, riesgos pendientes y limitaciones por fase |
