"""앱이 공유하는 객체(설정·DB·서명기 …). `app.state.services`에 하나."""

from __future__ import annotations

from dataclasses import dataclass, field

from fastapi import Request
from sqlalchemy import Engine

from autoco_agent.api.security import AttemptLimiter, SessionSigner
from autoco_agent.config import Settings
from autoco_agent.core.registry import NodeRegistry


@dataclass
class Services:
    settings: Settings
    db: Engine
    signer: SessionSigner
    registry: NodeRegistry
    limiter: AttemptLimiter = field(default_factory=AttemptLimiter)


def services_of(request: Request) -> Services:
    services: Services = request.app.state.services
    return services
