"""단계 실패 코드와 고정 문구. 화면·API는 이 코드로 분기하고 문구를 그대로 보여 준다."""

from __future__ import annotations

from enum import StrEnum


class StepErrorCode(StrEnum):
    INTERRUPTED = "INTERRUPTED"
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"
    INVALID_INPUT = "INVALID_INPUT"
    NODE_FAILED = "NODE_FAILED"
    MODEL_NOT_CONFIGURED = "MODEL_NOT_CONFIGURED"
    CLAUDE_TOO_OLD = "CLAUDE_TOO_OLD"
    MODEL_AUTH_FAILED = "MODEL_AUTH_FAILED"
    MODEL_RATE_LIMITED = "MODEL_RATE_LIMITED"
    MODEL_FAILED = "MODEL_FAILED"
    MODEL_TOOL_VIOLATION = "MODEL_TOOL_VIOLATION"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    GITHUB_NOT_CONFIGURED = "GITHUB_NOT_CONFIGURED"
    GITHUB_FAILED = "GITHUB_FAILED"
    GIT_FAILED = "GIT_FAILED"
    SANDBOX_UNAVAILABLE = "SANDBOX_UNAVAILABLE"
    LOOP_LIMIT = "LOOP_LIMIT"
    FEEDBACK_UNHANDLED = "FEEDBACK_UNHANDLED"
    CHANGE_EMPTY = "CHANGE_EMPTY"
    CHANGE_TOO_LARGE = "CHANGE_TOO_LARGE"
    CHECKS_NOT_CONFIGURED = "CHECKS_NOT_CONFIGURED"
    CHECKS_CONFIG_INVALID = "CHECKS_CONFIG_INVALID"
    CHECKS_FAILED_TO_START = "CHECKS_FAILED_TO_START"
    SENSITIVE_CHANGE = "SENSITIVE_CHANGE"
    SECRET_IN_CHANGE = "SECRET_IN_CHANGE"  # noqa: S105 - 오류 코드 이름
    MERGE_CONDITIONS_UNMET = "MERGE_CONDITIONS_UNMET"
    CI_TIMEOUT = "CI_TIMEOUT"
    FEEDBACK_TIMEOUT = "FEEDBACK_TIMEOUT"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    INTERNAL = "INTERNAL"


STEP_ERROR_MESSAGES: dict[StepErrorCode, str] = {
    StepErrorCode.INTERRUPTED: "서버가 멈춰 단계가 중단됐습니다(다시 하면 안 되는 노드)",
    StepErrorCode.TIMEOUT: "단계가 시간 제한을 넘어 멈췄습니다",
    StepErrorCode.CANCELLED: "실행이 취소됐습니다",
    StepErrorCode.INVALID_INPUT: "단계 입력이 올바르지 않습니다",
    StepErrorCode.NODE_FAILED: "노드가 실패했습니다",
    StepErrorCode.MODEL_NOT_CONFIGURED: "모델 CLI를 찾을 수 없거나 시작할 수 없습니다",
    StepErrorCode.CLAUDE_TOO_OLD: "claude CLI가 너무 오래됐습니다(2.1.248 이상 필요). 터미널에서 `claude update`를 실행하세요",
    StepErrorCode.MODEL_AUTH_FAILED: "모델 CLI 인증에 실패했습니다(터미널에서 다시 로그인하세요)",
    StepErrorCode.MODEL_RATE_LIMITED: "모델 사용량 한도에 걸렸습니다",
    StepErrorCode.MODEL_FAILED: "모델 실행이 실패했습니다",
    StepErrorCode.MODEL_TOOL_VIOLATION: "모델이 허용되지 않은 도구를 쓰려 해 멈췄습니다",
    StepErrorCode.INVALID_OUTPUT: "모델 결과가 정해진 모양이 아닙니다",
    StepErrorCode.GITHUB_NOT_CONFIGURED: "gh CLI를 찾을 수 없거나 로그인돼 있지 않습니다",
    StepErrorCode.GITHUB_FAILED: "GitHub 요청이 실패했습니다",
    StepErrorCode.GIT_FAILED: "git 명령이 실패했습니다",
    StepErrorCode.SANDBOX_UNAVAILABLE: "샌드박스를 쓸 수 없어 명령을 실행하는 단계를 시작하지 않았습니다(환경 점검을 보세요)",
    StepErrorCode.LOOP_LIMIT: "되돌림 횟수 상한에 닿아 멈췄습니다(마지막 지적은 단계 출력에 있습니다)",
    StepErrorCode.FEEDBACK_UNHANDLED: "되돌림 지적을 받을 연결이 없어 멈췄습니다(지적은 단계 출력에 있습니다)",
    StepErrorCode.CHANGE_EMPTY: "구현이 아무 파일도 바꾸지 않았습니다",
    StepErrorCode.CHANGE_TOO_LARGE: "변경이 크기 상한을 넘습니다",
    StepErrorCode.CHECKS_NOT_CONFIGURED: "검사 설정이 없습니다(레포의 .autoco-agent.yml도, 레포 관리에서 정한 검사 설정도 없음)",
    StepErrorCode.CHECKS_CONFIG_INVALID: "검사 설정 파일(.autoco-agent.yml)이 형식에 맞지 않습니다",
    StepErrorCode.CHECKS_FAILED_TO_START: "검사 명령을 시작할 수 없습니다",
    StepErrorCode.SENSITIVE_CHANGE: "민감 경로(.github/ 등)를 바꾼 변경이라 진행하지 않았습니다",
    StepErrorCode.SECRET_IN_CHANGE: "변경에 비밀값(토큰·키)이 있어 커밋·push하지 않았습니다",
    StepErrorCode.MERGE_CONDITIONS_UNMET: "병합 조건(로컬 검사·GitHub 검사·사람 승인)이 갖춰지지 않았습니다",
    StepErrorCode.CI_TIMEOUT: "GitHub 검사가 시간 제한 안에 끝나지 않았습니다",
    StepErrorCode.FEEDBACK_TIMEOUT: "기다리는 시간 안에 PR 승인도 지적도 없었습니다",
    StepErrorCode.BUDGET_EXCEEDED: "비용 한도에 닿아 모델 단계를 멈췄습니다(사용량 화면에서 한도를 바꿀 수 있습니다)",
    StepErrorCode.INTERNAL: "내부 오류로 단계가 실패했습니다",
}


def step_error_message(code: StepErrorCode) -> str:
    return STEP_ERROR_MESSAGES[code]
