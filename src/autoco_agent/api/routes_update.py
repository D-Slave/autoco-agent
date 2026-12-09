"""업데이트 안내(P2 API 4장): 상태 읽기, 그 버전의 띠 닫기, 확인 켜기·끄기."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.api.deps import services_of
from autoco_agent.runtime.update import UpdateChecker

router = APIRouter()


class DismissRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: str = Field(pattern=r"^\d{1,6}\.\d{1,6}\.\d{1,6}$")


class UpdateSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    enabled: bool


def _checker(request: Request) -> UpdateChecker:
    services = services_of(request)
    if services.updater is None:  # 앱이 늘 만든다(테스트에서 직접 만든 Services 대비)
        services.updater = UpdateChecker(services.settings, services.db)
    return services.updater


@router.get("/api/update")
async def update_status(request: Request) -> dict[str, Any]:
    return _checker(request).report()


@router.post("/api/update/dismiss")
async def dismiss(body: DismissRequest, request: Request) -> dict[str, Any]:
    checker = _checker(request)
    checker.dismiss(body.version)
    return checker.report()


@router.put("/api/update/settings")
async def update_settings(body: UpdateSettings, request: Request) -> dict[str, Any]:
    checker = _checker(request)
    checker.set_enabled(body.enabled)
    return checker.report()
