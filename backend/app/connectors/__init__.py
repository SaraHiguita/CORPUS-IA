"""Meeting platform connectors (phase 7). Registry of the adapters this server implements."""

from __future__ import annotations

from app.connectors.base import MeetingConnector
from app.connectors.meet import MeetConnector
from app.connectors.teams import TeamsConnector
from app.connectors.zoom import ZoomConnector

REGISTRY: dict[str, MeetingConnector] = {c.key: c for c in (TeamsConnector(), MeetConnector(), ZoomConnector())}


def get(provider: str) -> MeetingConnector | None:
    return REGISTRY.get(provider)
