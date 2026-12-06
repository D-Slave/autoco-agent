"""API 오류 모양 `{"error": {"code", "message", ...}}`(계약 0.1). 문구는 고정이고 사용자 값을 되풀이하지 않는다."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger(__name__)

MESSAGES: dict[str, str] = {
    "INVALID_JSON": "요청 본문이 JSON이 아닙니다",
    "UNAUTHENTICATED": "세션이 없습니다. run.sh가 출력한 주소로 다시 여세요",
    "INVALID_KEY": "열쇠가 맞지 않습니다",
    "FORBIDDEN_HOST": "허용되지 않은 Host입니다",
    "FORBIDDEN_ORIGIN": "허용되지 않은 출처의 요청입니다",
    "CSRF_INVALID": "CSRF 토큰이 없거나 맞지 않습니다",
    "NOT_FOUND": "없는 경로입니다",
    "METHOD_NOT_ALLOWED": "허용되지 않은 메서드입니다",
    "FLOW_NOT_FOUND": "흐름이 없습니다",
    "RUN_NOT_FOUND": "실행이 없습니다",
    "STEP_NOT_FOUND": "단계가 없습니다",
    "VERSION_CONFLICT": "다른 곳에서 먼저 고쳤습니다. 다시 불러오세요",
    "RUN_FINISHED": "이미 끝난 실행입니다",
    "STEP_NOT_WAITING": "사람 대기 중인 단계가 아닙니다",
    "INVALID_REQUEST": "요청 모양이 올바르지 않습니다",
    "FLOW_INVALID": "검증을 통과하지 못한 흐름은 실행할 수 없습니다",
    "INVALID_RUN_INPUTS": "실행 입력이 올바르지 않습니다",
    "TOO_MANY_ATTEMPTS": "열쇠를 너무 많이 틀렸습니다. 잠시 뒤 다시 하세요",
    "INTERNAL": "서버 오류입니다",
}


class ApiError(Exception):
    def __init__(self, status: int, code: str, **extra: Any) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.extra = extra


def error_body(code: str, **extra: Any) -> dict[str, Any]:
    return {"error": {"code": code, "message": MESSAGES[code], **extra}}


def error_response(status: int, code: str, **extra: Any) -> JSONResponse:
    return JSONResponse(error_body(code, **extra), status_code=status)


def safe_fields(errors: list[Any]) -> list[str]:
    """검증 오류의 칸 경로. 스키마에 없는 키(extra)·입력 값은 넣지 않는다."""
    fields: list[str] = []
    for err in errors:
        if err.get("type") in ("extra_forbidden", "json_invalid"):
            continue
        loc = [str(part) for part in err.get("loc", ()) if part != "body"]
        path = ".".join(loc)
        if path and path not in fields:
            fields.append(path)
    return fields


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return error_response(exc.status, exc.code, **exc.extra)

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = list(exc.errors())
        if any(err.get("type") == "json_invalid" for err in errors):
            return error_response(400, "INVALID_JSON")
        return error_response(422, "INVALID_REQUEST", fields=safe_fields(errors))

    @app.exception_handler(StarletteHTTPException)
    async def _http(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "INVALID_REQUEST")
        return error_response(exc.status_code, code)

    @app.exception_handler(Exception)
    async def _internal(_request: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled error: %s", type(exc).__name__)
        return error_response(500, "INTERNAL")
