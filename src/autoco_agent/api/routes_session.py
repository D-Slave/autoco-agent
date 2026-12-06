"""`POST /api/session`(열쇠 → 세션 쿠키), `GET /api/csrf`(계약 1장)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.api.deps import services_of
from autoco_agent.api.errors import ApiError
from autoco_agent.api.security import SESSION_COOKIE, SESSION_MAX_AGE

router = APIRouter()


class SessionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    key: str = Field(min_length=1, max_length=512)


class CsrfResponse(BaseModel):
    csrfToken: str


@router.post("/api/session")
async def create_session(body: SessionRequest, response: Response, request: Request) -> CsrfResponse:
    services = services_of(request)
    if services.limiter.blocked():
        raise ApiError(429, "TOO_MANY_ATTEMPTS")
    if not services.signer.key_matches(body.key):
        services.limiter.record_failure()
        raise ApiError(401, "INVALID_KEY")
    cookie, csrf_token = services.signer.issue_with_csrf()
    response.set_cookie(
        SESSION_COOKIE,
        cookie,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="strict",
        path="/",
        secure=False,  # http://127.0.0.1 전용(TLS 없음)
    )
    return CsrfResponse(csrfToken=csrf_token)


@router.get("/api/csrf")
async def csrf(request: Request) -> CsrfResponse:
    services = services_of(request)
    nonce: str = request.state.session_nonce
    return CsrfResponse(csrfToken=services.signer.csrf_for(nonce))
