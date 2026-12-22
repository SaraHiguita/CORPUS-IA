"""Report center (phase 9). Each list and file is built with the caller's own permissions."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, require
from app.core.errors import AppError
from app.core.ratelimit import limiter
from app.db.session import get_db
from app.schemas.common import OutModel
from app.services import report_center

router = APIRouter(prefix="/api/reports", tags=["reports"])


class AgentReportOut(OutModel):
    execution_id: str
    step_id: int
    title: str
    agent: str
    created_at: datetime


@router.get("/agents", response_model=list[AgentReportOut])
def agent_reports(ctx: AuthContext = Depends(require("agents:use")), db: Session = Depends(get_db)):
    return report_center.agent_reports(db, ctx.actor_ctx())


@router.get("/risks")
def risk_report(ctx: AuthContext = Depends(require("analytics:use")), db: Session = Depends(get_db)):
    if not limiter.hit(f"risk-report:{ctx.user.id}", 20, 3600):
        raise AppError(429, "rate_limited", "Demasiados reportes. Inténtelo más tarde.")
    data = report_center.risk_report(db, ctx.actor_ctx(), ctx.membership.department_id, ctx.org.name,
                                     ctx.user.full_name, can_analytics=True,
                                     can_meetings="meetings:use" in ctx.permissions)
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="reporte-de-riesgos.pdf"',
                             "Cache-Control": "no-store"})
