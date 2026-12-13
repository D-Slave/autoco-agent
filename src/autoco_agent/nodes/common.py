"""노드 공통: 포트 값 모양, GitHub 오류 → 단계 실패 코드, 신뢰하지 않는 글 태그."""

from __future__ import annotations

import html
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.registry import Failed
from autoco_agent.runtime.github import GitHubError
from autoco_agent.runtime.runners import MODEL_PATTERN, RunnerId

REPO_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}$"
_REPO = re.compile(REPO_PATTERN)
BODY_LIMIT = 100_000


def valid_repo(value: str) -> bool:
    return (
        bool(_REPO.match(value)) and value.split("/", 1)[1] not in (".", "..") and not value.endswith(".git")
    )


class RunnerValue(BaseModel):
    """`runner` 포트 값: 실행기 노드가 고른 실행기와 모델(비우면 CLI 기본 모델)."""

    model_config = ConfigDict(extra="ignore")

    runner: RunnerId
    model: str = Field(default="", pattern=MODEL_PATTERN, max_length=64)
    # 줄에서 덧붙인 스킬 id(스킬 노드, 설계 P4 2.1). 화면·기록용: 실제로 붙는 사본은 실행을 만들 때 그래프에서 정한다
    skills: list[str] = Field(default=[], max_length=64)


def runner_of_params(params: Any) -> RunnerValue:
    """옛 버전 AI 작업 노드: 속성의 실행기·모델."""
    return RunnerValue(runner=params.runner, model=params.model)


def runner_of_inputs(inputs: dict[str, Any]) -> RunnerValue | None:
    """새 버전 AI 작업 노드: `runner` 입력(실행기 노드). 틀리면 None(호출자가 INVALID_INPUT)."""
    value: RunnerValue | None = parse_input(RunnerValue, inputs.get("runner"))
    return value


RUNNER_INPUT_INVALID = "실행기 입력이 올바르지 않습니다"


class IssueValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    repo: str
    number: int = Field(ge=1)
    title: str = ""
    body: str = ""
    url: str = ""


class RepoValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    repo: str
    defaultBranch: str
    commit: str


class TaskValue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=20)
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(max_length=20_000)
    acceptanceCriteria: list[str] = Field(max_length=20)


class SpecValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str = Field(min_length=1, max_length=200)
    markdown: str = Field(min_length=1, max_length=200_000)
    # 사람용 요약(규칙을 통과한 것만). 예전 결과나 규칙을 어긴 결과는 None
    report: str | None = Field(default=None, max_length=8000)
    tasks: list[TaskValue] = Field(max_length=8)
    runner: str = "claude"


class ApprovalValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    approved: bool
    note: str = ""


def parse_input(model: type[BaseModel], value: Any) -> Any:
    """입력 포트 값을 모델로. 틀리면 None(호출자가 INVALID_INPUT)."""
    try:
        return model.model_validate(value)
    except ValidationError:
        return None


def github_failure(error: GitHubError) -> Failed:
    code = {
        "not_configured": StepErrorCode.GITHUB_NOT_CONFIGURED,
        "github": StepErrorCode.GITHUB_FAILED,
        "git": StepErrorCode.GIT_FAILED,
    }[error.kind]
    return Failed(code, error.detail)


def tag(name: str, text: str) -> str:
    """신뢰하지 않는 글을 태그로 감싼다(특수 문자 이스케이프)."""
    return f"<{name}>\n{html.escape(text, quote=True)}\n</{name}>"
