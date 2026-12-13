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
    "FLOW_NOT_ACTIVATABLE": "켤 수 없는 흐름입니다(검증을 통과하고 레포를 정한 라벨 트리거가 있어야 합니다)",
    "FLOW_ACTIVE": "켜져 있는 흐름은 지울 수 없습니다. 먼저 끄세요",
    "IMPORT_TOO_LARGE": "가져올 파일이 너무 큽니다(256KB까지)",
    "IMPORT_INVALID": "autoco-agent 흐름 파일이 아니거나 모양이 틀렸습니다",
    "RUN_NOT_FOUND": "실행이 없습니다",
    "STEP_NOT_FOUND": "단계가 없습니다",
    "WORKDIR_REMOVED": "작업 폴더를 이미 지워 볼 수 없습니다",
    "VERSION_CONFLICT": "다른 곳에서 먼저 고쳤습니다. 다시 불러오세요",
    "RUN_FINISHED": "이미 끝난 실행입니다",
    "STEP_NOT_WAITING": "사람 대기 중인 단계가 아닙니다",
    "INVALID_REQUEST": "요청 모양이 올바르지 않습니다",
    "FLOW_INVALID": "검증을 통과하지 못한 흐름은 실행할 수 없습니다",
    "INVALID_RUN_INPUTS": "실행 입력이 올바르지 않습니다",
    "TOO_MANY_ATTEMPTS": "열쇠를 너무 많이 틀렸습니다. 잠시 뒤 다시 하세요",
    "INTERNAL": "서버 오류입니다",
    "SKILL_NOT_FOUND": "스킬이 없습니다",
    "SKILL_INVALID": "스킬 파일이 규칙에 맞지 않습니다",
    "SKILL_TOO_LARGE": "스킬이 크기 상한을 넘습니다",
    "SKILL_CONTENT_CHANGED": "미리 본 뒤 내용이 바뀌었습니다. 다시 미리 보세요",
    "SKILL_UNAVAILABLE": "쓸 수 없는 스킬이 골라져 있습니다",
    "SKILL_BUILTIN": "내장 스킬은 고치거나 지울 수 없습니다",
    "SKILL_VERSION_CONFLICT": "다른 곳에서 먼저 고쳤습니다. 다시 불러오세요",
    "SKILL_NOT_UPDATABLE": "이 스킬은 업데이트 확인을 할 수 없습니다",
    "SOURCE_NOT_FOUND": "마켓플레이스 레포가 없습니다",
    "SOURCE_EXISTS": "이미 등록한 레포입니다",
    "MARKETPLACE_INVALID": "마켓플레이스·스킬 모음 형식이 아닙니다",
    "GITHUB_RATE_LIMITED": "GitHub 호출 한도에 걸렸습니다. 잠시 뒤 다시 하세요",
    "GITHUB_UNAVAILABLE": "gh CLI를 찾을 수 없거나 로그인돼 있지 않습니다",
    "GITHUB_NOT_FOUND": "GitHub에서 찾을 수 없습니다",
    "GITHUB_FAILED": "GitHub 요청이 실패했습니다",
    "DESIGN_FLOW_INVALID": "설계 흐름은 수동 시작과 AI 설계 노드를 하나씩 가져야 합니다",
    "BUDGET_EXCEEDED": "비용 한도에 닿아 실행을 시작하지 않았습니다(사용량 화면에서 한도를 바꿀 수 있습니다)",
    "INVALID_PERIOD": "기간이 올바르지 않습니다(시작이 끝보다 늦거나 366일을 넘습니다)",
    "SLACK_NOT_CONFIGURED": "Slack 웹훅 주소가 없거나 읽을 수 없습니다",
    "NOTIFY_FAILED": "알림을 보내지 못했습니다",
    "INVALID_REPO": "레포는 owner/name 모양이어야 합니다",
    "REPO_NOT_FOUND": "등록한 레포가 없습니다",
    "CHECKS_CONFIG_INVALID": "검사 설정 형식이 맞지 않습니다",
    "ISSUE_NOT_FOUND": "그 이슈가 없거나 PR입니다",
    "REPO_LIMIT": "레포는 200개까지 등록할 수 있습니다",
    "REPO_MISMATCH": "폴더의 origin 레포와 적은 레포가 다릅니다",
    "PATH_NOT_ALLOWED": "홈 폴더 아래의 절대 경로만 쓸 수 있습니다(데이터 폴더 제외)",
    "PATH_NOT_FOUND": "폴더가 없습니다",
    "FOLDER_UNREADABLE": "폴더를 읽을 수 없습니다",
    "NOT_GIT_REPO": "git 레포 폴더가 아닙니다",
    "NOT_GITHUB_REPO": "GitHub 레포가 아닙니다(origin이 없거나 다른 곳). owner/name을 직접 넣으세요",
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
