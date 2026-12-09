"""앱이 공유하는 객체(설정·DB·서명기·등록부·실행기). `app.state.services`에 하나."""

from __future__ import annotations

from dataclasses import dataclass, field

from fastapi import Request
from sqlalchemy import Engine

from autoco_agent.api.security import AttemptLimiter, SessionSigner
from autoco_agent.config import Settings
from autoco_agent.core.registry import NodeRegistry
from autoco_agent.runtime.environment import EnvironmentProbe
from autoco_agent.runtime.events import EventHub
from autoco_agent.runtime.executor import Executor
from autoco_agent.runtime.github_api import RepoInfoCache
from autoco_agent.runtime.notify.notifier import Notifier
from autoco_agent.runtime.poller import LabelPoller
from autoco_agent.runtime.update import UpdateChecker


@dataclass
class Services:
    settings: Settings
    db: Engine
    signer: SessionSigner
    registry: NodeRegistry
    hub: EventHub
    executor: Executor
    environment: EnvironmentProbe
    limiter: AttemptLimiter = field(default_factory=AttemptLimiter)
    repo_cache: RepoInfoCache = field(default_factory=RepoInfoCache)
    # 라벨 트리거 폴러(앱이 만든다)
    poller: LabelPoller | None = None
    # 알림기(앱이 만든다)
    notifier: Notifier | None = None
    # 업데이트 확인기(앱이 만든다)
    updater: UpdateChecker | None = None


def services_of(request: Request) -> Services:
    services: Services = request.app.state.services
    return services
