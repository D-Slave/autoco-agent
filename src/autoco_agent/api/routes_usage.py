"""사용량 API(P2 API 1장 `GET /api/usage`)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request

from autoco_agent.api.deps import services_of
from autoco_agent.api.errors import ApiError
from autoco_agent.db import usage as usage_repo
from autoco_agent.db.models import utcnow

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
