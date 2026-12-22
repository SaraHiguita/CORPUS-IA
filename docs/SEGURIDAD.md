# Pruebas de seguridad — CORPUS AI (fase 8)

Matriz de cobertura de la sección 26 del prompt maestro y resultado de las pruebas de penetración
automatizadas. **No es una certificación ni una auditoría externa.** Las pruebas demuestran que los
controles enumerados funcionan en los casos probados; no prueban la ausencia de vulnerabilidades.
CORPUS AI no se declara «seguro» ni «invulnerable».

Ejecución completa: `scripts\test.ps1` (pytest contra MySQL real, bandit, pip-audit, npm audit,
lint, build y escaneo de secretos). Los recorridos de extremo a extremo con navegador real se
describen en `docs/REGISTRO.md`.

## 1. Pruebas de penetración automatizadas por matriz de rutas

`backend/tests/test_pentest.py` recorre **todas** las rutas que la aplicación registra (no una
lista escrita a mano: una ruta nueva queda cubierta automáticamente).

| Ataque | Resultado esperado | Resultado (22-12-2026) |
|---|---|---|
| Cada ruta privada sin sesión | 401 | Sin excepciones |
| Cada ruta que cambia estado, sin token CSRF | 403 `csrf_failed` | Sin excepciones |
| Propietario de otra organización usando identificadores reales de documentos, conjuntos de datos, reuniones, conversaciones, incidentes, solicitudes y miembros de la víctima, en cada ruta que los recibe | Nunca 2xx ni 500; ningún contenido de la víctima en la respuesta | Sin fugas |
| Cada POST/PATCH con cuerpos hostiles (inyección SQL, XSS, plantillas, JNDI, recorrido de rutas, 20 000 caracteres, tipos equivocados, JSON inválido) | Nunca 500; errores en formato `{"error": …}` sin trazas internas | Sin errores 500 |
| Inyección SQL en parámetros de consulta | Inerte; cadena de auditoría intacta | OK |
| Recorrido de rutas e identificadores malformados | 404/405/422 | OK |
| JWT manipulado (clave ajena, `alg: none`, otra organización, vencido, basura) | 401 | OK |
| XSS almacenado | Devuelto como JSON con `nosniff` y CSP `default-src 'none'`; React lo escapa | OK |
| Escalada de privilegios (darse rol de propietario, crear propietarios, actuar sobre quien tiene más privilegios, `organization_id` en el cuerpo) | 403 o ignorado | OK |
| Miembro suspendido | Pierde el acceso de inmediato | OK |

Además, en tiempo real: 30 respuestas 403/404 en 5 minutos para una persona o IP generan el
evento `resource_probing` (posible enumeración de identificadores).

## 2. Matriz de la sección 26

Leyenda: archivo de pruebas en `backend/tests/`. «E2E» = recorrido con servidores reales y navegador.

### Identidad y acceso
| Control | Pruebas |
|---|---|
| Contraseñas (Argon2id, política, cambio obligatorio, bloqueo progresivo) | `test_crypto_passwords.py`, `test_auth_flow.py`, E2E fase 1 |
| MFA (TOTP, repetición, recuperación) | `test_mfa.py` |
| Sesiones, renovación rotatoria, reutilización detectada | `test_sessions_tokens.py`, `test_security_ops.py` (manipulación de sesión) |
| Revocación (propia, de administrador, por suspensión, por incidente) | `test_sessions_tokens.py`, `test_auth_flow.py`, `test_isolation.py`, `test_security_ops.py`, E2E fase 8 |
| Roles y antiescalada | `test_isolation.py`, `test_pentest.py` |

### Aislamiento
| Control | Pruebas |
|---|---|
| Organizaciones | `test_isolation.py`, `test_pentest.py` (matriz) |
| Usuarios, departamentos, documentos restringidos | `test_documents.py`, `test_analytics.py` |
| RAG (lo restringido nunca sale; solo lo visible para la persona) | `test_chat.py`, `test_ai_adversarial.py` |
| Memoria (conversaciones privadas de su autor) | `test_chat.py` |
| Cachés | No hay cachés de contenido compartidas; la caché de prompts es del proveedor y por solicitud |
| Agentes (no ven datos de otros) | `test_agents.py` |
| Reuniones, grabaciones, transcripciones | `test_meetings.py`, `test_pentest.py` |
| Incidentes y solicitudes de privacidad | `test_security_ops.py`, `test_pentest.py` |

### Aplicación
| Control | Pruebas |
|---|---|
| Inyección SQL | `test_web_and_audit.py`, `test_pentest.py` |
| XSS | `test_pentest.py`, `test_ai_adversarial.py`; el cliente no usa `dangerouslySetInnerHTML` |
| CSRF | `test_web_and_audit.py`, `test_pentest.py` (todas las rutas) |
| SSRF | `test_connectors.py` (lista de hosts permitidos, redirecciones manuales) |
| IDOR | `test_pentest.py` (matriz entre organizaciones), detección `resource_probing` |
| Recorrido de rutas / manipulación de archivos | `test_documents.py`, `test_pentest.py`, `test_backup.py` (rutas del respaldo) |
| Abuso de API | Límites por IP, por persona y por función; `test_chat.py`, `test_agents.py`, `test_auth_flow.py` |

### IA
| Control | Pruebas |
|---|---|
| Inyección directa e indirecta (documentos) | `test_ai_adversarial.py`, `test_chat.py` |
| Instrucciones maliciosas en transcripciones | `test_meetings.py` (solo se conserva lo que tiene evidencia literal) |
| Exfiltración y fuga de secretos | `test_chat.py`, `test_ai_adversarial.py` (secretos enmascarados también dentro de documentos) |
| Recuperación no autorizada | `test_chat.py`, `test_ai_adversarial.py` |
| Manipulación de agentes y abuso de herramientas | `test_agents.py`, `test_ai_adversarial.py` (sin herramientas de red, código ni SQL libre) |
| Comportamiento del modelo real ante inyecciones | **Pendiente**: `test_claude_live.py` se ejecutará cuando se configure el proveedor definitivo |

### Reuniones
| Control | Pruebas |
|---|---|
| Consentimiento, conexión autorizada, pausa/detención | `test_meetings.py`, `test_connectors.py` |
| Marcas de tiempo, transcripción, hablantes | `test_meetings.py` (incluye transcripción local real) |
| Informes, decisiones, compromisos sin inventar | `test_meetings.py` |
| Acceso a grabaciones, retención y eliminación | `test_meetings.py` |
| Revocación de permisos e integraciones | `test_connectors.py`, `test_security_ops.py` (contención) |
| Integraciones reales | Solo hasta el endpoint de tokens de cada plataforma (E2E fase 7); sin cuentas registradas no hay prueba completa |

### Operación
| Control | Pruebas |
|---|---|
| Restauración de respaldos | `test_backup.py` (restauración real que recupera datos), E2E fase 8 |
| Revocación de credenciales | `test_security_ops.py` (sesiones, integraciones), `test_connectors.py` |
| Auditoría | `test_web_and_audit.py` (cadena), triggers de solo anexado en todas las tablas de evidencia |
| Retención y eliminación | `test_meetings.py`, `test_backup.py` (depuración) |
| Gestión de incidentes | `test_security_ops.py`, E2E fase 8 |

## 3. Herramientas compatibles con Windows

| Tipo | Herramienta | Uso |
|---|---|---|
| Análisis estático | bandit | `app/` sin hallazgos abiertos; las excepciones llevan `nosec` con justificación |
| Dependencias | pip-audit, npm audit | Una excepción documentada (Pillow, GHSA-rr9w-vmjp-9cg9, `docs/REGISTRO.md` fase 4) |
| Secretos | Escaneo por patrones en `scripts\test.ps1` | Claves privadas, JWT, contraseñas de MySQL, claves de cifrado y de respaldo, claves de API, secretos OAuth, tokens |
| Pruebas dinámicas | `test_pentest.py` (en proceso) y E2E fase 8 (contra el servidor en ejecución) | |

No se usaron escáneres comerciales ni servicios externos (prohibidos o no disponibles en el entorno).

## 4. Riesgos que estas pruebas no cubren

- Ataques de denegación de servicio distribuidos y agotamiento de recursos del equipo.
- Vulnerabilidades de MySQL, Windows, Python o del navegador.
- Errores lógicos en combinaciones no previstas por las pruebas.
- Respuesta de un modelo real a inyecciones elaboradas (pendiente del proveedor).
- Ingeniería social y robo del equipo (mitigado por el cifrado, no eliminado).

Recomendación: auditoría externa antes de manejar datos de producción sensibles.
