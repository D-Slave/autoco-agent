"""`GET /api/health`(계약 1.1): 세션 없이 받는 준비 확인. 비밀값을 돌려주지 않는다."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request

from autoco_agent.api.deps import services_of
from autoco_agent.health import CHALLENGE_PATTERN, proof

router = APIRouter()


@router.get("/api/health")
async def health(request: Request, challenge: Annotated[str, Query(max_length=128)] = "") -> dict[str, Any]:
    nonce = services_of(request).settings.instance_nonce
    instance = proof(nonce, challenge) if nonce and CHALLENGE_PATTERN.match(challenge) else None
    return {"ok": True, "instance": instance}
