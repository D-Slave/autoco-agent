"""`github.clone`: 이슈의 레포 기본 브랜치를 실행 작업 폴더(`runs/<id>/repo`)에 얕게 복제한다."""

from __future__ import annotations

import shutil
from typing import Any

from pydantic import BaseModel, ConfigDict

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.permissions import Permission
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec, Succeeded
from autoco_agent.nodes.common import IssueValue, github_failure, parse_input, valid_repo
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.github import GitHub, GitHubError


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="레포 가져오기")


async def execute(ctx: StepContext, params: Params, inputs: dict[str, Any]) -> NodeResult:
    issue = parse_input(IssueValue, inputs.get("issue"))
    if issue is None or not valid_repo(issue.repo):
        return Failed(StepErrorCode.INVALID_INPUT, "이슈 입력이 올바르지 않습니다")
    target = ctx.work_dir / "repo"
    if target.is_symlink():
        target.unlink()
    elif target.exists():
        shutil.rmtree(target)  # 재시작 때 다시 복제
    github = GitHub(ctx)
    try:
        url = github.clone_url(issue.repo)
        await github.git(
            ["clone", "--depth", "1", "--no-tags", "--single-branch", "--", url, str(target)],
            ctx.work_dir,
            with_token=True,
        )
        commit = (await github.git(["rev-parse", "HEAD"], target)).text.strip()
        branch = (await github.git(["symbolic-ref", "--short", "HEAD"], target)).text.strip()
    except GitHubError as error:
        return github_failure(error)
    ctx.log("worker", f"{branch} 브랜치를 가져왔습니다({commit[:12]})")
    return Succeeded({"repo": {"repo": issue.repo, "defaultBranch": branch, "commit": commit}})


DEFINITION = NodeDefinition(
    NodeSpec(
        type="github.clone",
        type_version=1,
        title="레포 가져오기",
        description="기본 브랜치를 실행 작업 폴더에 얕게 복제한다",
        category="github",
        inputs=(Port("issue", PortType.ISSUE, "이슈"),),
        outputs=(Port("repo", PortType.REPO, "레포"),),
        params_model=Params,
        permissions=frozenset({Permission.READ_REPO}),
        timeout_seconds=600,
        retry_safe=True,
    ),
    execute,
)
