"""`GET /api/environment`(계약 5장)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request

from autoco_agent.api.deps import services_of
from autoco_agent.runtime.notify import channels
from autoco_agent.runtime.notify.envfile import slack_config

router = APIRouter()


@router.get("/api/environment")
async def environment(request: Request, refresh: Annotated[int, Query(ge=0, le=1)] = 0) -> dict[str, Any]:
    services = services_of(request)
    snapshot = await services.environment.snapshot(refresh=bool(refresh))
    if refresh and services.updater is not None:
        # 새로고침 때 업데이트도 다시 확인한다(P2 설계 6.3, 기다리지 않는다)
        services.updater.kick()
    # 알림(P2 API 6장): 매번 다시 본다(Slack 주소 파일은 보낼 때마다 다시 읽는다)
    tool = channels.find_desktop_tool(services.settings.child_path)
    return {
        **snapshot,
        "notifications": {
            "desktop": tool.name if tool else None,
            "slackConfigured": slack_config(services.settings.data_dir).url is not None,
        },
    }
