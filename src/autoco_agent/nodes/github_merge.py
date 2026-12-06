"""`github.merge`: 병합 조건이 모두 갖춰졌을 때만 PR을 병합한다(설계 P1 1장 병합 안전·5장).

조건(하나라도 빠지면 `MERGE_CONDITIONS_UNMET`, 덧붙임에 빠진 것):
1. 로컬 검사(`check.run`)가 PR 머리 커밋에서 통과. 머리가 우리 `github.pr` v3이 검사 뒤에 올린 설계 문서 커밋이면,
   GitHub에서 그 커밋의 부모가 검사한 커밋이고 바뀐 파일이 그 문서 하나뿐인지 다시 확인한다.
2. GitHub 검사(`github.wait_ci`)가 같은 머리 커밋에서 통과.
3. 사람 승인(`approval`)이 승인 값.
그리고 GitHub의 PR이 지금도 열려 있고, 머리 커밋·기본 브랜치가 그대로여야 한다.
민감 경로를 바꾼 변경은 늘 거부한다(`SENSITIVE_CHANGE`, 설계 5.1: 그 병합은 사람이 GitHub에서 한다).

병합은 `gh pr merge --match-head-commit <sha>`(그 사이 누가 push하면 GitHub가 거절한다). 브랜치는 지우지 않는다.
다시 하면 안 되는 노드다.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.permissions import Permission
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec, Succeeded
from autoco_agent.nodes.common import ApprovalValue, github_failure, parse_input
from autoco_agent.nodes.pr_value import PrValue, as_dict
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.github import GitHub, GitHubError
from autoco_agent.runtime.github_api import GitHubApi, GitHubApiError, repo_path


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="병합")

    method: Literal["merge", "squash", "rebase"] = Field(
        default="merge",
        title="병합 방식",
        json_schema_extra={"x-widget": "select", "x-enum-titles": ["병합 커밋", "스쿼시", "리베이스"]},
    )


def static_conditions(pr: PrValue, approval: ApprovalValue) -> list[str]:
    """입력만으로 판단하는 조건 중 빠진 것(GitHub 확인 전)."""
    missing: list[str] = []
    local = pr.localChecks
    if local is None or not local.passed:
        missing.append("로컬 검사 통과")
    elif local.checkedSha != pr.headSha and not pr.docCommit:
        missing.append("로컬 검사가 PR 머리 커밋에서 돈 것")
    if pr.ci is None or not pr.ci.passed:
        missing.append("GitHub 검사 통과")
    elif pr.ci.checkedSha != pr.headSha:
        missing.append("GitHub 검사가 PR 머리 커밋에서 돈 것")
    if not approval.approved:
        missing.append("사람 승인")
    return missing


def doc_commit_ok(commit: Any, checked_sha: str, doc_path: str) -> bool:
    """머리 커밋이 '검사한 커밋 위에 설계 문서 하나만 더한 커밋'인지(GitHub `commits/{sha}` 응답)."""
    if not isinstance(commit, dict):
        return False
    parents = commit.get("parents")
    files = commit.get("files")
    if not isinstance(parents, list) or len(parents) != 1 or not isinstance(files, list):
        return False
    names = [f.get("filename") for f in files if isinstance(f, dict)]
    return parents[0].get("sha") == checked_sha and names == [doc_path]


def live_conditions(pull: Any, pr: PrValue) -> list[str]:
    if not isinstance(pull, dict):
        return ["GitHub PR 정보"]
    missing: list[str] = []
    if pull.get("state") != "open" or pull.get("merged"):
        missing.append("PR이 열려 있음")
    head, base = as_dict(pull.get("head")), as_dict(pull.get("base"))
    if head.get("sha") != pr.headSha:
        missing.append("PR 머리 커밋이 검사한 커밋 그대로임")
    if pr.baseBranch and base.get("ref") != pr.baseBranch:
        missing.append("기본 브랜치가 그대로임")
    return missing


async def execute(ctx: StepContext, params: Params, inputs: dict[str, Any]) -> NodeResult:
    pr = parse_input(PrValue, inputs.get("pr"))
    approval = parse_input(ApprovalValue, inputs.get("approval"))
    if pr is None or approval is None or not pr.is_code_pr() or pr.number < 1:
        return Failed(
            StepErrorCode.INVALID_INPUT, "PR·승인 입력이 올바르지 않습니다(github.pr v3이 낸 PR이어야 합니다)"
        )
    if pr.sensitive:
        return Failed(StepErrorCode.SENSITIVE_CHANGE, "민감 경로를 바꾼 PR은 사람이 GitHub에서 병합하세요")
    ctx.require(Permission.MERGE)
    missing = static_conditions(pr, approval)
    api = GitHubApi(ctx.settings, ctx)
    try:
        if not missing and pr.localChecks is not None and pr.localChecks.checkedSha != pr.headSha:
            commit = await api.get(repo_path(pr.repo, "commits", pr.headSha))
            if not doc_commit_ok(commit, pr.localChecks.checkedSha, pr.docPath):
                missing.append("로컬 검사가 PR 머리 커밋에서 돈 것")
        if not missing:
            missing += live_conditions(await api.get(repo_path(pr.repo, "pulls", str(pr.number))), pr)
    except GitHubApiError as error:
        return Failed(
            StepErrorCode.GITHUB_NOT_CONFIGURED
            if error.kind == "unavailable"
            else StepErrorCode.GITHUB_FAILED,
            "PR 상태를 읽지 못했습니다",
        )
    if missing:
        ctx.log("worker", "병합 조건이 빠졌습니다: " + ", ".join(missing), is_error=True)
        return Failed(StepErrorCode.MERGE_CONDITIONS_UNMET, "빠진 조건: " + ", ".join(missing))
    return await _merge(ctx, api, pr, params.method)


async def _merge(ctx: StepContext, api: GitHubApi, pr: PrValue, method: str) -> NodeResult:
    args = [
        "pr",
        "merge",
        str(pr.number),
        "--repo",
        pr.repo,
        f"--{method}",
        "--match-head-commit",
        pr.headSha,
    ]
    try:
        await GitHub(ctx).gh(args)
    except GitHubError as error:
        return github_failure(error)
    ctx.log("worker", f"PR #{pr.number}을 병합했습니다({method}, {pr.headSha[:12]})")
    merge_commit: str | None = None
    try:
        pull = await api.get(repo_path(pr.repo, "pulls", str(pr.number)))
        sha = pull.get("merge_commit_sha") if isinstance(pull, dict) else None
        merge_commit = sha if isinstance(sha, str) else None
    except GitHubApiError:
        ctx.log("worker", "병합 커밋을 읽지 못했습니다(병합은 됐습니다)")
    value = pr.model_copy(update={"merged": True, "mergeCommit": merge_commit})
    return Succeeded({"pr": value.model_dump(mode="json")})


DEFINITION = NodeDefinition(
    NodeSpec(
        type="github.merge",
        type_version=1,
        title="병합",
        description="로컬 검사·GitHub 검사·사람 승인이 모두 그 커밋에 있을 때만 PR을 병합한다",
        category="github",
        inputs=(Port("pr", PortType.PR, "PR"), Port("approval", PortType.APPROVAL, "승인")),
        outputs=(Port("pr", PortType.PR, "PR"),),
        params_model=Params,
        permissions=frozenset({Permission.GITHUB_WRITE, Permission.MERGE}),
        timeout_seconds=300,
        retry_safe=False,
    ),
    execute,
)
