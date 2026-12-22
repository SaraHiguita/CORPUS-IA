# Respaldos y recuperación — CORPUS AI

Procedimiento operativo para quien administra el servidor (Windows). Implementa la sección 16 del
prompt maestro. **Una copia no se considera válida hasta comprobar que puede restaurarse.**

## 1. Qué se respalda

| Elemento | ¿Incluido? | Cómo |
|---|---|---|
| Base de datos `corpus_ai` (todas las tablas, triggers incluidos) | Sí | `mysqldump --single-transaction` (instantánea coherente, sin bloquear la aplicación) |
| Documentos, conjuntos de datos y archivos de reuniones | Sí | Los archivos ya cifrados de `%LOCALAPPDATA%\CorpusAI\storage\<organización>\…`, tal cual |
| Grabaciones | Solo las que siguen existiendo | La retención las borra al vencer; un respaldo nunca «revive» lo vencido: al restaurar se vuelve a aplicar la retención |
| Índices y datos derivados (fragmentos, índice de texto completo, análisis, informes) | Sí | Están en la base de datos; el índice FULLTEXT se reconstruye al cargar |
| Registros críticos (auditoría encadenada, eventos de seguridad, incidentes) | Sí | En la base de datos; la verificación recalcula la cadena de auditoría restaurada |
| Configuración (`backend\.env`) | **No** | Contiene secretos. Se guarda aparte (ver §5) |
| Claves (`DATA_ENCRYPTION_KEYS`, `BACKUP_ENCRYPTION_KEY`) | **No** | Nunca viajan dentro del respaldo (ver §5) |

## 2. Cómo se protege

- **Cifrado**: AES-256-GCM en bloques de 1 MiB con clave propia (`BACKUP_ENCRYPTION_KEY`, distinta de
  las claves de datos). Cada bloque se autentica junto con su posición y la cabecera: un archivo
  truncado, reordenado, alterado o con bytes añadidos se rechaza. Ni el volcado ni los nombres de los
  archivos quedan en claro; nada se escribe sin cifrar en el disco, ni siquiera temporalmente.
- **Doble cifrado de los datos sensibles**: los campos y archivos que ya estaban cifrados en la
  aplicación siguen cifrados con sus propias claves dentro del respaldo.
- **Acceso restringido**:
  - carpeta `%LOCALAPPDATA%\CorpusAI\backups` con permisos solo para el usuario de Windows que ejecuta CORPUS AI;
  - cuenta MySQL `corpus_backup` de solo lectura (SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT);
  - cuenta `corpus_restore`, que solo puede tocar la base de prueba `corpus_ai_restore`;
  - las contraseñas se pasan a `mysqldump`/`mysql` en un archivo temporal con permisos restringidos que se borra al terminar, nunca en la línea de comandos.
- **Integridad**: SHA-256 del archivo completo en el registro y en un archivo `.json` adjunto (solo
  metadatos), más SHA-256 de cada entrada dentro del contenedor.
- **Protección contra eliminación accidental**: los archivos `.cbk` quedan de solo lectura; el
  registro `backup_records` no admite borrados (trigger): un respaldo depurado queda marcado
  `eliminada` con su fecha.
- **Registro**: cada creación, verificación, depuración y restauración queda en la auditoría. Un
  fallo genera además un evento de seguridad de severidad alta, visible en Administración › Seguridad.

## 3. Puesta en marcha (una vez)

```powershell
.\scripts\setup-backup.ps1        # cuentas MySQL, base corpus_ai_restore, carpeta, clave de respaldo en .env
.\scripts\backup.ps1              # primer respaldo + verificación
```

Tarea programada diaria con el usuario actual, sin privilegios elevados (no se activa sola; en este equipo se registró el 22-12-2026, aprobada por el usuario, y su primera ejecución produjo una copia verificada).

```powershell
.\scripts\register-backup-task.ps1 -At 02:30     # registrar (se ejecuta con la sesión de Windows iniciada)
.\scripts\register-backup-task.ps1 -WhenLoggedOff # también sin sesión iniciada (consola de administrador)
.\scripts\register-backup-task.ps1 -Remove       # quitar
```

Con el modo por defecto, si el equipo estaba apagado o sin sesión a esa hora, la copia se hace en cuanto sea posible. MySQL debe estar en ejecución (`scripts\start-mysql.ps1`); si no lo está, la tarea falla y no queda ninguna copia de ese día. Revise el estado en el centro de seguridad.

## 4. Operación

| Tarea | Comando (desde `backend`, con el entorno virtual) |
|---|---|
| Respaldo + verificación + depuración | `..\scripts\backup.ps1` |
| Solo respaldo con verificación | `python -m app.cli backup` |
| Verificar un respaldo existente | `python -m app.cli backup-verify <id>` |
| Ver el registro | `python -m app.cli backup-list` |
| Depurar vencidos | `python -m app.cli backup-prune` |
| Restaurar | ver §6 |

**Verificación (automática después de cada respaldo).** Comprueba el SHA-256, descifra el
contenedor, carga el volcado en `corpus_ai_restore` con la cuenta `corpus_restore`, compara las
filas de cada tabla con el manifiesto, recalcula la cadena de auditoría restaurada, descifra cada
archivo con el identificador sacado de las filas restauradas, descifra una muestra de campos
cifrados (títulos de reuniones y conversaciones) y vacía la base de prueba. Solo entonces el
respaldo pasa a `verificada`. Si algo falla queda `fallida` con el motivo (`checksum_mismatch`,
`container_invalid`, `count_mismatch`, `missing_files`, `audit_chain_broken`, `field_undecryptable`…).

**Retención.** `BACKUP_KEEP_DAYS` (30 por defecto) y `BACKUP_MIN_KEEP` (7): se borran los respaldos
más antiguos que el plazo, pero nunca el último verificado ni menos de `BACKUP_MIN_KEEP` verificados.

**Datos eliminados por solicitud de un titular.** Siguen dentro de los respaldos anteriores hasta
que estos vencen (máximo `BACKUP_KEEP_DAYS`). Esto debe indicarse en la respuesta a la solicitud.
Al restaurar un respaldo antiguo, las eliminaciones posteriores se pierden: revise la cola de
solicitudes de privacidad resueltas después de la fecha del respaldo y vuelva a aplicarlas.

## 5. Claves y configuración (fuera del respaldo)

Sin estas claves un respaldo **no se puede usar**:

- `BACKUP_ENCRYPTION_KEY`: descifra el contenedor.
- `DATA_ENCRYPTION_KEYS` (todas las versiones usadas): descifra campos y archivos de la aplicación.
  El manifiesto de cada respaldo lista los identificadores de clave (no las claves) que había.

Guárdelas por separado del servidor y de los respaldos (por ejemplo, en un gestor de contraseñas
corporativo o en sobre sellado con custodia), con acceso de dos personas. Si las claves se guardan
junto a los respaldos, el cifrado no protege nada. Copie también `backend\.env` por la misma vía.

Para tener una copia fuera del equipo, copie los `.cbk` (ya cifrados) a un medio externo o a otra
ubicación de la red interna; el archivo `.json` adjunto no contiene secretos.

## 6. Restauración

Solo por línea de comandos, con la aplicación detenida:

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli backup-restore --file "%LOCALAPPDATA%\CorpusAI\backups\<archivo>.cbk" --confirm "RESTAURAR corpus_ai"
```

Qué hace, en orden:

1. Se niega si la aplicación responde en el puerto 8000 o si la frase de confirmación no coincide.
2. **Verifica el respaldo completo en la base de prueba** antes de tocar nada real.
3. Hace un respaldo de seguridad del estado actual (`pre-restauracion`).
4. Reemplaza las tablas de `corpus_ai` (cuenta `corpus_migrator`) y carga el volcado.
5. Mueve la carpeta de almacenamiento actual a `storage.before-restore-<fecha>` (no la borra) y
   escribe los archivos del respaldo.
6. Aplica migraciones pendientes y roles del sistema, sincroniza el registro de respaldos y vuelve a
   aplicar la retención de reuniones.
7. Registra la restauración en la auditoría y como evento de seguridad.

Después: inicie la aplicación, revise Administración › Seguridad (cadena de auditoría «Íntegra»),
compruebe con una persona usuaria que ve sus datos y documente la recuperación en el incidente
correspondiente. Cuando todo esté confirmado puede borrar `storage.before-restore-<fecha>`.

## 7. Pruebas que lo respaldan

`backend/tests/test_backup.py` (contra MySQL real): ida y vuelta del contenedor; rechazo de
truncado, bit alterado, bytes añadidos, bloques reordenados y clave equivocada; respaldo verificado
por restauración real; borrado de un documento y **restauración que lo recupera descifrable**; un
respaldo manipulado se marca `fallida` y genera evento; depuración que conserva el último
verificado; negativa a restaurar sin frase o con la aplicación en marcha.

Restauración probada en este equipo el 22-12-2026 (base de pruebas y base principal). Repita una
restauración completa de prueba al menos una vez por trimestre y regístrela.

## 8. Límites conocidos

- El volcado usa una fila por `INSERT` para poder contar filas exactas: es más lento con bases muy
  grandes. Medido: unos 20–30 s con la base actual.
- Si la retención borra un archivo justo entre el volcado y la copia de archivos, la verificación
  marca el respaldo como fallido (`missing_files`); el siguiente respaldo lo resuelve.
- No hay copia fuera del equipo automatizada (la sección 3 prohíbe servicios en la nube); se
  documenta como riesgo en `docs/REGISTRO.md`.
