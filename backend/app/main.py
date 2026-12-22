from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.agents import runtime
from app.api import (routes_admin, routes_agents, routes_analytics, routes_auth, routes_chat, routes_documents,
                     routes_me)
from app.core.config import get_settings
from app.core.errors import AppError, install_error_handlers
from app.core.middleware import SecurityMiddleware
from app.db.session import get_engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Executions that were mid-run when the server stopped cannot resume a model turn.
    n = runtime.recover_interrupted()
    if n:
        logging.getLogger("corpus.agents").warning("marked %d interrupted agent execution(s)", n)
    yield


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
              routes_chat.admin, routes_documents.router, routes_analytics.router, routes_agents.router):
        app.include_router(r)

    # Same-origin in practice (Vite proxy / reverse proxy); CORS kept explicit and narrow.
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PATCH", "DELETE"],
                       allow_headers=["Content-Type", "X-CSRF-Token"])
    app.add_middleware(SecurityMiddleware)
    return app


app = create_app()
