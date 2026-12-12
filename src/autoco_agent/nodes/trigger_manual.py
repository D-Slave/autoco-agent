"""`trigger.manual`: 실행 시작 때 레포(owner/name)·이슈 번호를 받고, gh로 이슈 제목·본문을 읽는다."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.permissions import Permission
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec, Succeeded
from autoco_agent.nodes.common import BODY_LIMIT, REPO_PATTERN, github_failure, valid_repo
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.github import GitHub, GitHubError

OPTIONAL_REPO = r"^$|" + REPO_PATTERN


def _check_repo(value: str) -> str:
    if value and not valid_repo(value):
        raise ValueError("invalid repository")
    return value


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="수동 시작")

    defaultRepo: str = Field(
        default="",
        title="기본 레포",
        description="실행할 때 레포를 비워 두면 쓰는 owner/name",
        pattern=OPTIONAL_REPO,
        max_length=140,
        json_schema_extra={"x-widget": "repo"},
    )

    @field_validator("defaultRepo")
    @classmethod
    def _repo_name(cls, value: str) -> str:
        return _check_repo(value)


class RunInputs(BaseModel):
    model_config = ConfigDict(extra="forbid", title="실행 입력")

    repo: str = Field(
        default="",
        title="레포",
        description="owner/name (비우면 기본 레포)",
        pattern=OPTIONAL_REPO,
        max_length=140,
        json_schema_extra={"x-widget": "repo"},
    )
    issue: int = Field(title="이슈 번호", ge=1, le=1_000_000_000)

    @field_validator("repo")
    @classmethod
    def _repo_name(cls, value: str) -> str:
        return _check_repo(value)


async def execute(ctx: StepContext, params: Params, inputs: dict[str, Any]) -> NodeResult:
    repo = str(ctx.run_inputs.get("repo") or params.defaultRepo)
    number = ctx.run_inputs.get("issue")
    if not valid_repo(repo) or not isinstance(number, int) or number < 1:
        return Failed(StepErrorCode.INVALID_INPUT, "레포(owner/name)와 이슈 번호가 필요합니다")
    return await read_issue(ctx, repo, number)


async def read_issue(ctx: StepContext, repo: str, number: int) -> NodeResult:
    """gh로 이슈 제목·본문을 읽어 `issue` 출력으로(트리거 노드 공통)."""
    try:
        data = await GitHub(ctx).gh_json(
            ["issue", "view", str(number), "--repo", repo, "--json", "number,title,body,url"]
        )
    except GitHubError as error:
        return github_failure(error)
    if not isinstance(data, dict):
        return Failed(StepErrorCode.GITHUB_FAILED, "이슈 응답 모양이 다릅니다")
    issue = {
        "repo": repo,
        "number": number,
        "title": str(data.get("title") or "")[:1000],
        "body": str(data.get("body") or "")[:BODY_LIMIT],
        "url": str(data.get("url") or ""),
    }
    ctx.log("worker", f"이슈 #{number}를 읽었습니다")
    return Succeeded({"issue": issue})


DEFINITION = NodeDefinition(
    NodeSpec(
        type="trigger.manual",
        type_version=1,
        title="수동 시작",
        description="실행할 때 레포와 이슈 번호를 받아 이슈 제목·본문을 읽는다",
        category="trigger",
        inputs=(),
        outputs=(Port("issue", PortType.ISSUE, "이슈"),),
        params_model=Params,
        permissions=frozenset({Permission.READ_REPO}),
        timeout_seconds=120,
        retry_safe=True,
        trigger=True,
        run_inputs_model=RunInputs,
    ),
    execute,
)
