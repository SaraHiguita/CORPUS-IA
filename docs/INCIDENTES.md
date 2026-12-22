# Gestión de incidentes de seguridad — CORPUS AI

Procedimiento (sección 27 del prompt maestro) y cómo se ejecuta en la plataforma
(Administración › Seguridad › Incidentes). Lo usan quienes tienen el permiso `security:manage`
(roles Propietario y Oficial de seguridad); quienes tienen `security:read` pueden consultarlo.

## Reglas

- Un incidente **no se borra ni se oculta**: no existe la operación de eliminar, y la línea de
  tiempo es de solo anexado (triggers de base de datos). Se cierra documentado.
- Los textos (descripción, notas, causa raíz, medidas, verificación) se guardan cifrados.
- Cada acción queda además en la auditoría encadenada.
- La evidencia técnica se conserva de forma controlada: registros de auditoría y eventos de
  seguridad (inmutables), y los identificadores de los eventos relacionados en el incidente.

## Etapas

| # | Etapa | En la plataforma |
|---|---|---|
| 1 | **Detección** | Alertas automáticas (abajo), eventos de seguridad o reporte de una persona. «Registrar incidente», también desde un evento («Abrir incidente»), que queda vinculado |
| 2 | **Clasificación** | Categoría, severidad y si involucra datos personales. Etapa «Clasificado» |
| 3 | **Contención** | Sobre una persona de la organización: cerrar todas sus sesiones, suspender su acceso (también cierra sesiones) o revocar sus autorizaciones de Teams/Meet/Zoom. Efecto inmediato; registra la hora de contención |
| 4 | **Investigación** | Notas y evidencias en la línea de tiempo; Auditoría y Eventos de seguridad como fuente |
| 5 | **Recuperación** | Restaurar datos si hace falta (`docs/RESPALDOS.md` §6), restablecer contraseñas, reconectar integraciones |
| 6 | **Notificación** | Decisión explícita: «Hay que notificar» o «No corresponde notificar», con justificación; si hay que notificar, se registra cuándo se hizo |
| 7 | **Documentación** | Toda la línea de tiempo |
| 8 | **Causa raíz** | Campo obligatorio para cerrar |
| 9 | **Medidas correctivas** | Campo obligatorio para cerrar |
| 10 | **Verificación posterior** | Campo obligatorio para cerrar: cómo se comprobó que las medidas funcionan |

No se puede retroceder de etapa ni cerrar sin contención, causa raíz, medidas correctivas,
verificación posterior y decisión de notificación (y su registro, si aplica).

**Datos personales (Ley 1581 de 2012).** Si el incidente compromete datos personales, la
organización evalúa con su área jurídica el reporte a la Superintendencia de Industria y Comercio
y la comunicación a los titulares. La plataforma registra la decisión y la fecha; **no** decide por
la organización ni envía comunicaciones externas (regla 32).

## Detección automática

Cada hora (y con «Ejecutar detección ahora») se evalúa la última hora de auditoría. Cada alerta es
un evento `detection.<regla>` y no se repite para el mismo sujeto en dos horas.

| Regla | Umbral por hora | Severidad |
|---|---|---|
| Intentos repetidos de autenticación (por persona) | 10 fallos | Alta |
| Accesos denegados repetidos (por persona) | 15 | Alta |
| Descargas masivas de documentos o datos | 40 | Alta |
| Consultas masivas (análisis + asistente) | 200 | Media |
| Exportaciones inusuales de informes | 25 | Media |
| Cambios de permisos o altas en la organización | 10 | Media |
| Uso excesivo de agentes | 30 | Media |
| Uso irregular de integraciones (fallos) | 15 | Media |
| Agentes con herramientas denegadas | 5 eventos | Media |
| Manipulación de sesión (token de renovación reutilizado) | 1 evento | Alta |
| Acceso desde una dirección nueva (sin uso en 30 días) | 1 | Baja |

En tiempo real, además:
- bloqueo de cuenta tras fallos de contraseña y límite por dirección IP (fase 1);
- **sondeo de recursos**: 30 respuestas 403/404 en 5 minutos para una persona o IP genera
  `resource_probing` (posible enumeración de identificadores de otra organización; la respuesta
  sigue siendo 404);
- cadena de auditoría alterada: `audit_chain_broken` (crítico).

Los umbrales están en `backend/app/services/security.py` (`RULES`) y deben ajustarse al uso real
de cada organización después de unas semanas.

## Acciones rápidas por tipo

| Situación | Primera acción |
|---|---|
| Contraseña filtrada | Contención «Cerrar sesiones» + restablecer contraseña (Usuarios) + exigir MFA |
| Cuenta usada por un tercero | «Suspender acceso»; revisar Auditoría filtrando por la persona |
| Token de integración comprometido | «Revocar autorizaciones de Teams/Meet/Zoom»; si es la app de la organización, cambiar el secreto en Integraciones (invalida todas las conexiones) |
| Abuso de la IA o de agentes | Desactivar el agente (Agentes) o el asistente (IA); revisar la línea de tiempo de la ejecución |
| Pérdida o corrupción de datos | `docs/RESPALDOS.md` §6 |
| Clave de cifrado expuesta | Rotar `DATA_ENCRYPTION_KEYS` (nueva clave primero en la lista) y `BACKUP_ENCRYPTION_KEY`; hacer respaldo nuevo |

## Límites

- La contención actúa sobre personas de la organización; cerrar todas las sesiones de toda la
  plataforma o detener el servidor se hace desde el servidor.
- La detección se basa en umbrales simples sobre la auditoría, no en aprendizaje automático: produce
  falsos positivos y puede no ver ataques lentos.
