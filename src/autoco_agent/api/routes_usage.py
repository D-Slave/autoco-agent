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
) -> dict[str, Any]:
    del bucket  # 지금은 day만
    try:
        period = usage_repo.usage_period(created_from, created_to, utcnow())
    except usage_repo.InvalidPeriod:
        raise ApiError(422, "INVALID_PERIOD") from None
    return usage_repo.usage_report(services_of(request).db, period, flow_id)
