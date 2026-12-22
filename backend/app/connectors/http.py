"""Outbound HTTP for platform connectors.

- Only HTTPS, only to the hosts each connector declares (no URL from a client or a platform
  response is followed outside that list: SSRF protection).
- Redirects are followed by hand, up to three, and only to allowed hosts; the Authorization
  header is dropped when the host changes (pre-signed download links do not need it).
- Responses are read with a size limit; bodies are never logged and never echoed to users. Only a
  platform error code that looks like an identifier is kept, for diagnosis.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.config import get_settings
from app.core.errors import AppError

log = logging.getLogger("corpus.connectors")
# httpx logs every request URL at INFO; platform URLs can carry meeting links or signed download
# parameters, so only its warnings are kept.
logging.getLogger("httpx").setLevel(logging.WARNING)

_transport: httpx.BaseTransport | None = None
_CODE = re.compile(r"^[A-Za-z][A-Za-z0-9_.\-]{0,59}$")
MAX_JSON = 8 * 1_048_576


def set_transport(transport: httpx.BaseTransport | None) -> None:
    """Tests replace the network with an httpx.MockTransport. Production never calls this."""
    global _transport
    _transport = transport


class ConnectorError(AppError):
    def __init__(self, status: int, code: str, message: str, platform_code: str | None = None):
        details = {"platform_code": platform_code} if platform_code else None
        super().__init__(status, code, message, details)
        self.platform_code = platform_code


def reconnect(message: str = "La autorización con la plataforma venció o fue revocada. Vuelva a conectar su cuenta.") -> ConnectorError:
    return ConnectorError(409, "reconnect_required", message)


@dataclass
class Response:
    status: int
    headers: httpx.Headers
    content: bytes

    def json(self) -> dict:
        import json
        try:
            value = json.loads(self.content.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ConnectorError(502, "platform_bad_response", "La plataforma devolvió una respuesta no válida.") from None
        if not isinstance(value, dict):
            raise ConnectorError(502, "platform_bad_response", "La plataforma devolvió una respuesta no válida.")
        return value


def platform_code(resp: Response) -> str | None:
    """Pulls an identifier-like error code out of the common error shapes; nothing else."""
    try:
        body = resp.json()
    except ConnectorError:
        return None
    candidates: list[object] = []
    err = body.get("error")
    if isinstance(err, dict):
        inner = err.get("innerError") or err.get("innererror") or {}
        if isinstance(inner, dict):
            candidates.append(inner.get("code"))
        candidates += [err.get("code"), err.get("status")]
    else:
        candidates.append(err)
    candidates += [body.get("code"), body.get("reason")]
    for c in candidates:
        if isinstance(c, (str, int)) and _CODE.match(str(c)):
            return str(c)
    return None


def raise_for(resp: Response, what: str) -> None:
    """Maps a platform failure to a stable, content-free error."""
    if resp.status < 400:
        return
    code = platform_code(resp)
    log.warning("connector call failed what=%s status=%s platform_code=%s", what, resp.status, code)
    if resp.status == 401:
        raise reconnect()
    if resp.status == 403:
        raise ConnectorError(409, "platform_permission",
                             "La plataforma no concedió acceso a este recurso. Revise que su cuenta y la "
                             "configuración de la organización lo permitan.", code)
    if resp.status == 404:
        raise ConnectorError(404, "platform_not_found", "La plataforma no encontró el recurso o ya no está disponible.",
                             code)
    if resp.status == 429:
        raise ConnectorError(429, "platform_rate_limited",
                             "La plataforma limitó temporalmente las solicitudes. Intente de nuevo en unos minutos.", code)
    if resp.status >= 500:
        raise ConnectorError(502, "platform_unavailable", "La plataforma no está disponible en este momento.", code)
    raise ConnectorError(502, "platform_rejected", "La plataforma rechazó la solicitud.", code)


def _allowed(url: str, hosts: tuple[str, ...]) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or parts.username or parts.password:
        return False
    return any(host == h or (h.startswith(".") and host.endswith(h)) for h in hosts)


def request(method: str, url: str, *, hosts: tuple[str, ...], token: str | None = None,
            headers: dict[str, str] | None = None, data: dict[str, str] | None = None,
            params: dict[str, str] | None = None, auth: tuple[str, str] | None = None,
            max_bytes: int = MAX_JSON, what: str = "call") -> Response:
    s = get_settings()
    if not _allowed(url, hosts):
        raise ConnectorError(502, "platform_bad_response", "La plataforma indicó una dirección no permitida.")
    hdrs = {"Accept": "application/json", "User-Agent": "CORPUS-AI-connector"}
    hdrs.update(headers or {})
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    first_host = urlsplit(url).hostname
    with httpx.Client(transport=_transport, timeout=s.connector_timeout_seconds, follow_redirects=False) as client:
        for _ in range(4):
            try:
                with client.stream(method, url, headers=hdrs, data=data, params=params, auth=auth) as r:
                    if r.status_code in (301, 302, 303, 307, 308) and "location" in r.headers:
                        nxt = urljoin(str(r.request.url), r.headers["location"])
                        if not _allowed(nxt, hosts):
                            raise ConnectorError(502, "platform_bad_response",
                                                 "La plataforma redirigió a una dirección no permitida.")
                        if urlsplit(nxt).hostname != first_host:
                            hdrs.pop("Authorization", None)
                        url, params, data = nxt, None, None
                        if r.status_code == 303:
                            method = "GET"
                        continue
                    declared = r.headers.get("content-length")
                    if declared and declared.isdigit() and int(declared) > max_bytes:
                        raise ConnectorError(413, "platform_file_too_large", "El archivo supera el tamaño permitido.")
                    buf = bytearray()
                    for chunk in r.iter_bytes():
                        buf += chunk
                        if len(buf) > max_bytes:
                            raise ConnectorError(413, "platform_file_too_large", "El archivo supera el tamaño permitido.")
                    return Response(r.status_code, r.headers, bytes(buf))
            except httpx.TimeoutException:
                log.warning("connector timeout what=%s", what)
                raise ConnectorError(504, "platform_timeout", "La plataforma tardó demasiado en responder.") from None
            except httpx.HTTPError as exc:
                log.warning("connector network error what=%s type=%s", what, type(exc).__name__)
                raise ConnectorError(502, "platform_unreachable", "No fue posible comunicarse con la plataforma.") from None
    raise ConnectorError(502, "platform_bad_response", "La plataforma redirigió demasiadas veces.")
