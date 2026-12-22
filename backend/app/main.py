from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.agents import runtime
from app.api import (routes_admin, routes_agents, routes_analytics, routes_auth, routes_chat, routes_documents,
                     routes_connectors, routes_me, routes_meetings, routes_reports, routes_security)
from app.core.config import get_settings
from app.core.errors import AppError, install_error_handlers
from app.core.middleware import SecurityMiddleware
from app.db.session import get_engine, get_sessionmaker
from app.meetings import jobs
from app.services import meetings, security

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


RETENTION_INTERVAL_SECONDS = 3600


def _retention_loop(stop: threading.Event) -> None:
    """Applies each organization's meeting retention policy at startup and then every hour."""
    log = logging.getLogger("corpus.meetings")
    while not stop.is_set():
        db = get_sessionmaker()()
        try:
            totals = meetings.apply_retention(db)
            if any(totals.values()):
                log.info("retention applied %s", totals)
        except Exception as exc:  # noqa: BLE001 - keep the loop alive; retry next hour
            log.error("retention failed type=%s", type(exc).__name__)
        finally:
            db.close()
        db = get_sessionmaker()()
        try:
            security.run_detection(db)       # suspicious-activity rules over the last hour (phase 8)
        except Exception as exc:  # noqa: BLE001
            logging.getLogger("corpus.security").error("detection failed type=%s", type(exc).__name__)
        finally:
            db.close()
        stop.wait(RETENTION_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Executions that were mid-run when the server stopped cannot resume a model turn.
    n = runtime.recover_interrupted()
    if n:
        logging.getLogger("corpus.agents").warning("marked %d interrupted agent execution(s)", n)
    n = jobs.recover_interrupted()
    if n:
        logging.getLogger("corpus.meetings").warning("marked %d interrupted meeting job(s)", n)
    stop = threading.Event()
    if get_settings().environment != "test":
        threading.Thread(target=_retention_loop, args=(stop,), name="meeting-retention", daemon=True).start()
    try:
        yield
    finally:
        stop.set()


def create_app() -> FastAPI:
    s = get_settings()
    dev = s.environment == "development"
    app = FastAPI(
        title=s.app_name,
        lifespan=lifespan,
        docs_url="/api/docs" if dev else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if dev else None,
    )
    install_error_handlers(app)

    health = APIRouter(prefix="/api/health", tags=["health"])

    @health.get("")
    def live() -> dict:
        return {"status": "ok"}

    @health.get("/ready")
    def ready() -> dict:
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:
            raise AppError(503, "not_ready", "La base de datos no está disponible.") from None
        return {"status": "ok"}

    for r in (health, routes_auth.router, routes_me.router, routes_admin.router, routes_chat.router,
              routes_chat.admin, routes_documents.router, routes_analytics.router, routes_agents.router,
              routes_meetings.router, routes_meetings.admin, routes_connectors.router, routes_connectors.admin,
              routes_security.router, routes_security.me, routes_security.privacy_admin,
              routes_documents.kb_router, routes_reports.router):
        app.include_router(r)

    # Same-origin in practice (Vite proxy / reverse proxy); CORS kept explicit and narrow.
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PATCH", "DELETE"],
                       allow_headers=["Content-Type", "X-CSRF-Token"])
    app.add_middleware(SecurityMiddleware)
    return app


app = create_app()
