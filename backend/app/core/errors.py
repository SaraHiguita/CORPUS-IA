"""Uniform error responses. Internal details and stack traces never reach the client."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("corpus.errors")


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}


def not_found(resource: str = "Recurso") -> AppError:
    return AppError(404, "not_found", f"{resource} no encontrado.")


def forbidden(message: str = "No tiene permiso para esta acción.") -> AppError:
    return AppError(403, "forbidden", message)


def unauthorized(message: str = "Sesión no válida o vencida.") -> AppError:
    return AppError(401, "unauthorized", message)


def _body(code: str, message: str, request: Request, details: dict | None = None) -> dict:
    payload = {"code": code, "message": message, "request_id": getattr(request.state, "request_id", None)}
    if details:
        payload["details"] = details
    return {"error": payload}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError):
        return JSONResponse(_body(exc.code, exc.message, request, exc.details), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        # Report where the problem is, never echo the submitted values (could be secrets).
        fields = [
            {"loc": [str(p) for p in e.get("loc", ())][1:], "type": e.get("type"), "msg": e.get("msg")}
            for e in exc.errors()
        ]
        return JSONResponse(
            _body("validation_error", "Los datos enviados no son válidos.", request, {"fields": fields}),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed", 413: "payload_too_large"}.get(exc.status_code, "http_error")
        message = exc.detail if isinstance(exc.detail, str) and exc.status_code < 500 else "Error en la solicitud."
        return JSONResponse(_body(code, message, request), status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.error("unhandled error request_id=%s path=%s type=%s",
                  getattr(request.state, "request_id", "-"), request.url.path, type(exc).__name__,
                  exc_info=exc)
        return JSONResponse(
            _body("internal_error", "Ocurrió un error interno. Intente de nuevo más tarde.", request),
            status_code=500,
        )
