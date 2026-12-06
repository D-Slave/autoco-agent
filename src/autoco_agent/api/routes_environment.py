"""`GET /api/environment`(계약 5장)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request

from autoco_agent.api.deps import services_of

router = APIRouter()


@router.get("/api/environment")
async def environment(request: Request, refresh: Annotated[int, Query(ge=0, le=1)] = 0) -> dict[str, Any]:
    return await services_of(request).environment.snapshot(refresh=bool(refresh))
