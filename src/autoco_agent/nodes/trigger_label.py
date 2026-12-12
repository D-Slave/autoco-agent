"""`trigger.issue_label`: 레포 이슈에 라벨이 붙으면 서버 폴러가 실행을 시작한다(설계 P1 7.1).

- 사람이 직접 실행하지 않는다(`runInputsSchema` 없음). 폴러가 실행 입력 `{repo, issue}`와 트리거 정보를 넣는다.
- 실행되면 `trigger.manual`처럼 gh로 이슈 제목·본문을 읽는다. 실행 입력의 레포가 속성의 레포와 다르면 실패.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.permissions import Permission
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec
from autoco_agent.nodes.common import REPO_PATTERN, valid_repo
from autoco_agent.nodes.trigger_manual import read_issue
from autoco_agent.runtime.context import StepContext

LABEL_PATTERN = r"^[^\x00-\x1f,]{1,50}$"


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="라벨 트리거")

    repo: str = Field(
        default="",
        title="레포",
        description="owner/name",
        pattern=r"^$|" + REPO_PATTERN,
        max_length=140,
        json_schema_extra={"x-widget": "repo"},
    )
    label: str = Field(
        default="autoco", title="라벨", description="이 라벨이 붙으면 실행한다", pattern=LABEL_PATTERN
    )
    pollMinutes: int = Field(default=5, ge=2, le=60, title="확인 주기(분)")

    @field_validator("repo")
    @classmethod
    def _repo(cls, value: str) -> str:
        if value and not valid_repo(value):
            raise ValueError("invalid repository")
        return value

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("label is empty")
        return value


async def execute(ctx: StepContext, params: Params, inputs: dict[str, Any]) -> NodeResult:
    repo = ctx.run_inputs.get("repo")
    number = ctx.run_inputs.get("issue")
    if not params.repo or repo != params.repo or not isinstance(number, int) or number < 1:
        return Failed(StepErrorCode.INVALID_INPUT, "라벨 트리거 실행 입력이 속성의 레포와 맞지 않습니다")
    return await read_issue(ctx, params.repo, number)


DEFINITION = NodeDefinition(
    NodeSpec(
        type="trigger.issue_label",
        type_version=1,
        title="라벨 트리거",
        description="흐름을 켜 두면 이슈에 라벨이 붙을 때(쓰기 권한자가 단 것만) 실행한다",
        category="trigger",
        inputs=(),
        outputs=(Port("issue", PortType.ISSUE, "이슈"),),
        params_model=Params,
        permissions=frozenset({Permission.READ_REPO}),
        timeout_seconds=120,
        retry_safe=True,
        trigger=True,
    ),
    execute,
)
