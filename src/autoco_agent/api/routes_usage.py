"""사용량 API(P2 API 1장 `GET /api/usage`)·비용 한도(P5 API 4장 `GET/PUT /api/usage/limits`)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from autoco_agent.api.deps import Services, services_of
from autoco_agent.api.errors import ApiError
from autoco_agent.db import budget
from autoco_agent.db import usage as usage_repo
from autoco_agent.db.models import utcnow
from autoco_agent.db.skills import VersionConflict

router = APIRouter()


@router.get("/api/usage")
async def get_usage(
    request: Request,
    created_from: Annotated[datetime | None, Query(alias="from")] = None,
    created_to: Annotated[datetime | None, Query(alias="to")] = None,
    flow_id: Annotated[str | None, Query(alias="flowId", max_length=64)] = None,
    bucket: Annotated[Literal["day"], Query()] = "day",
    timezone: Annotated[str | None, Query(alias="tz", max_length=64)] = None,
) -> dict[str, Any]:
    """날짜 묶기는 `tz`(IANA, 없거나 모르면 서버 지역 시간대)로, 단계 사용량은 단계 시작 시각 기준(설계 P5 3.3)."""
    del bucket  # 지금은 day만
    try:
        period = usage_repo.usage_period(created_from, created_to, utcnow(), timezone)
    except usage_repo.InvalidPeriod:
        raise ApiError(422, "INVALID_PERIOD") from None
    return usage_repo.usage_report(services_of(request).db, period, flow_id)


# 비용 한도(설계 P5 4장) ─────────────────────────────────────────────────────────────────
MAX_COST_USD = 1_000_000.0
MAX_TOKENS = 10**12


class LimitBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    costUsd: float | None = Field(default=None, gt=0, le=MAX_COST_USD)
    tokens: int | None = Field(default=None, gt=0, le=MAX_TOKENS)

    def limit(self) -> budget.Limit:
        cost = round(self.costUsd, 2) if self.costUsd is not None else None
        return budget.Limit(cost_usd=cost if cost else None, tokens=self.tokens)


class LimitsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: int = Field(ge=0)
    timezone: str | None = Field(default=None, max_length=64)
    run: LimitBody = Field(default_factory=LimitBody)
    day: LimitBody = Field(default_factory=LimitBody)
    month: LimitBody = Field(default_factory=LimitBody)
    warnAt: float = Field(default=budget.DEFAULT_WARN_AT, ge=0.5, le=1.0)

    @field_validator("timezone")
    @classmethod
    def known_zone(cls, value: str | None) -> str | None:
        if value is not None and usage_repo.zone_of(value) is None:
            raise ValueError("unknown timezone")
        return value


def limits_json(services: Services) -> dict[str, Any]:
    limits, version = budget.load_limits(services.db)
    now = utcnow()
    windows = budget.windows(limits, now)
    used = budget.used_now(services.db, limits, now)
    return {
        "limits": limits.public(),
        "version": version,
        # 하루·한 달 경계에 쓰는 시간대(저장한 것, 없으면 서버 지역 시간대)
        "timezone": limits.timezone or usage_repo.local_zone()[1],
        "used": {
            scope: {
                **used[scope].public(),
                "start": usage_repo.iso_utc(window.start),
                "end": usage_repo.iso_utc(window.end),
            }
            for scope, window in windows.items()
        },
        # 지금 실행을 시작하면 막히는 한도(하루·한 달). 없으면 null
        "exceeded": _public(budget.check_start(services.db, now)),
    }


def _public(breach: budget.Breach | None) -> dict[str, Any] | None:
    return None if breach is None else {**breach.public(), "detail": breach.text()}


@router.get("/api/usage/limits")
async def get_limits(request: Request) -> dict[str, Any]:
    return limits_json(services_of(request))


@router.put("/api/usage/limits")
async def put_limits(body: LimitsUpdate, request: Request) -> dict[str, Any]:
    """한도를 바꾼다(비운 칸은 한도 없음). 버전이 다르면 409 VERSION_CONFLICT. 80% 알림 기록은 지운다."""
    services = services_of(request)
    limits = budget.Limits(
        timezone=body.timezone or "",
        run=body.run.limit(),
        day=body.day.limit(),
        month=body.month.limit(),
        warn_at=round(body.warnAt, 2),
    )
    try:
        budget.save_limits(services.db, limits, body.version)
    except VersionConflict:
        raise ApiError(409, "VERSION_CONFLICT") from None
    return limits_json(services)
