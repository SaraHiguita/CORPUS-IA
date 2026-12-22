"""Pure ASGI middlewares: request id, body-size limit, CSRF, security headers, global rate limit."""

from __future__ import annotations

import json
import re
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings
from app.core.ratelimit import limiter
from app.core.security import constant_time_equals

CSRF_COOKIE = "corpus_csrf"
CSRF_HEADER = b"x-csrf-token"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
UPLOAD_PATHS = frozenset({"/api/documents", "/api/analytics/datasets"})
_MEETING_UPLOAD = re.compile(r"^/api/meetings/[0-9a-f-]{36}/(files|transcript|capture/chunks)$")
MULTIPART_OVERHEAD = 65_536


def upload_limit(method: str, path: str) -> int:
    """Body size allowed for this request: only upload endpoints get more than the default."""
    s = get_settings()
    if method == "POST":
        if path in UPLOAD_PATHS:
            return s.max_upload_bytes + MULTIPART_OVERHEAD
        m = _MEETING_UPLOAD.match(path)
        if m:
            kind = m.group(1)
            size = {"files": s.max_media_bytes, "transcript": s.max_transcript_bytes}.get(
                kind, s.max_capture_chunk_bytes)
            return size + MULTIPART_OVERHEAD
    return s.max_body_bytes


def _cookie(scope: Scope, name: str) -> str | None:
    for k, v in scope.get("headers", []):
        if k == b"cookie":
            for part in v.decode("latin-1").split(";"):
                key, _, value = part.strip().partition("=")
                if key == name:
                    return value
    return None


def _header(scope: Scope, name: bytes) -> str | None:
    for k, v in scope.get("headers", []):
        if k == name:
            return v.decode("latin-1")
    return None


async def _json_error(send: Send, status: int, code: str, message: str, request_id: str | None) -> None:
    body = json.dumps({"error": {"code": code, "message": message, "request_id": request_id}}).encode()
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
        (b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff"),
    ]})
    await send({"type": "http.response.body", "body": body})


class SecurityMiddleware:
    """Single middleware so the order of checks is explicit:
    request id -> global rate limit -> body size -> CSRF -> app -> security headers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        settings = get_settings()
        request_id = uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        path: str = scope.get("path", "")
        method: str = scope.get("method", "GET")
        client_ip = (scope.get("client") or ("unknown", 0))[0]

        if not limiter.hit(f"global:{client_ip}", 600, 60):
            await _json_error(send, 429, "rate_limited", "Demasiadas solicitudes. Espere un momento.", request_id)
            return

        # Body size limit (declared length + streamed length). Only the upload endpoints get more room.
        max_bytes = upload_limit(method, path)
        declared = _header(scope, b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > max_bytes:
            await _json_error(send, 413, "payload_too_large", "La solicitud es demasiado grande.", request_id)
            return

        # CSRF: double-submit cookie for every state-changing API call
        if method in UNSAFE_METHODS and path.startswith("/api/"):
            cookie = _cookie(scope, CSRF_COOKIE)
            header = _header(scope, CSRF_HEADER)
            if not cookie or not header or not constant_time_equals(cookie, header):
                await _json_error(send, 403, "csrf_failed", "Token CSRF ausente o inválido.", request_id)
                return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > max_bytes:
                    raise _BodyTooLarge()
            return message

        is_docs = settings.environment == "development" and (path.startswith("/api/docs") or path == "/api/openapi.json")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                if message.get("status") in (403, 404) and path.startswith("/api/") and not path.startswith("/api/auth"):
                    await _note_probe(scope, client_ip)
                headers = list(message.get("headers", []))
                extra = [
                    (b"x-request-id", request_id.encode()),
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                    (b"cross-origin-opener-policy", b"same-origin"),
                    (b"cross-origin-resource-policy", b"same-origin"),
                ]
                if not is_docs:
                    extra.append((b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"))
                if path.startswith("/api/"):
                    extra.append((b"cache-control", b"no-store"))
                if settings.environment == "production":
                    extra.append((b"strict-transport-security", b"max-age=63072000; includeSubDomains"))
                existing = {k.lower() for k, _ in headers}
                headers.extend((k, v) for k, v in extra if k not in existing)
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, limited_receive, send_with_headers)
        except _BodyTooLarge:
            await _json_error(send, 413, "payload_too_large", "La solicitud es demasiado grande.", request_id)


class _BodyTooLarge(Exception):
    pass


PROBE_LIMIT = 30          # denied/not-found API answers for one signed-in user (or IP) ...
PROBE_WINDOW = 300        # ... within this window raise one "resource_probing" event per window


async def _note_probe(scope: Scope, client_ip: str) -> None:
    """Many 403/404 answers in a short time look like ID enumeration (IDOR probing), e.g. trying the
    identifiers of another organization. The answers themselves stay 404: this only raises an alert."""
    state = scope.get("state") or {}
    user, org = state.get("auth_user"), state.get("auth_org")
    subject = f"u:{user}" if user else f"ip:{client_ip}"
    if limiter.hit(f"probe:{subject}", PROBE_LIMIT, PROBE_WINDOW):
        return
    if not limiter.hit(f"probe-alert:{subject}", 1, PROBE_WINDOW):
        return
    from anyio import to_thread

    from app.services import audit
    await to_thread.run_sync(lambda: audit.security_event(
        "resource_probing", "high", org_id=org, user_id=user, ip=client_ip,
        details={"denied_or_missing": PROBE_LIMIT, "window_seconds": PROBE_WINDOW}))
