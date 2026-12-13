"""`github.pr` v3: 구현 브랜치(`change`)를 push하고 코드 변경 PR을 연다(설계 P1 5장).

- 민감 경로를 바꾼 변경은 사람 승인(`approval`)이 연결돼 승인됐을 때만 연다(아니면 `SENSITIVE_CHANGE`, 설계 5.1).
  승인이 연결돼 있는데 반려 값이면 열지 않는다.
- 작업 브랜치가 `change.headSha`에 있어야 한다(다른 커밋이면 `INVALID_INPUT`).
- `docPath`를 주면 설계 문서를 그 브랜치에 커밋 하나로 더한다(v2와 같은 경로 규칙). 비면 넣지 않는다(기본).
- 본문: 설계 제목·태스크, 구현 요약, 바뀐 파일, 로컬 검사 결과. 이슈가 있으면 `Refs #n`(닫는 낱말은 쓰지 않는다).
- 되돌림 회차에서 다시 돌면 이미 열린 그 브랜치의 PR을 다시 쓰고 새 커밋만 push한다.
- push 전에 `baseSha..HEAD`에서 비밀값을 다시 찾는다(구현 커밋·설계 문서 커밋 모두, `SECRET_IN_CHANGE`).
- 다시 하면 안 되는 노드다(push·PR).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.permissions import Permission
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec, Succeeded
from autoco_agent.nodes.change import IDENTITY, ChangeValue, SecretInChange, guard_secrets, secret_failure
from autoco_agent.nodes.common import ApprovalValue, SpecValue, github_failure, parse_input
from autoco_agent.nodes.design_report import demote
from autoco_agent.nodes.github_pr import (
    DOC_PATH_LIMIT,
    PR_URL,
    DocPathConflict,
    check_doc_path,
    design_document,
    render_doc_path,
    safe_target,
    write_doc,
)
from autoco_agent.nodes.pr_value import PrValue
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.github import GitHub, GitHubError

BODY_FILES = 50
SUMMARY_LIMIT = 2000


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="코드 PR")

    draft: bool = Field(default=False, title="초안 PR", description="PR을 초안(draft)으로 연다")
    docPath: str = Field(
        default="",
        title="설계 문서 경로",
        description="비우면 설계 문서를 넣지 않는다. 쓰면 v2와 같은 틀({date}·{number}, .md로 끝남)",
        max_length=DOC_PATH_LIMIT,
    )

    @field_validator("docPath")
    @classmethod
    def _doc_path(cls, value: str) -> str:
        return check_doc_path(value) if value else value


def _one_line(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit]


def pr_title(change: ChangeValue, spec: SpecValue | None) -> str:
    if spec is not None:
        return _one_line(spec.title, 200)
    first = change.summary.strip().splitlines()[0] if change.summary.strip() else ""
    return _one_line(first, 200) or "autoco-agent 변경"


def pr_body(change: ChangeValue, spec: SpecValue | None, issue: int | None, doc: str | None) -> str:
    lines = ["autoco-agent가 만든 변경입니다.", ""]
    if spec is not None:
        lines += [f"## 설계: {_one_line(spec.title, 200)}", ""]
        if spec.report:
            lines += ["<details><summary>설계 요약</summary>", "", demote(spec.report), "", "</details>", ""]
        lines += [f"- {task.key}. {_one_line(task.title, 200)}" for task in spec.tasks]
        lines.append("")
    if change.summary.strip():
        lines += ["## 구현 요약", "", change.summary.strip()[:SUMMARY_LIMIT], ""]
    lines += ["## 바뀐 파일", ""]
    lines += [f"- `{f.path}` (+{f.added} −{f.removed})" for f in change.files[:BODY_FILES]]
    hidden = max(0, len(change.files) - BODY_FILES) + change.truncatedFiles
    if hidden:
        lines.append(f"- … 그 밖 {hidden}개")
    if doc:
        lines.append(f"- `{doc}` (설계 문서)")
    lines += ["", "## 로컬 검사", ""]
    checks = change.checks
    if checks is None:
        lines.append("- 돌리지 않음")
    else:
        lines.append(f"- {'통과' if checks.passed else '실패'} ({checks.checkedSha[:12]})")
        lines += [f"  - {'✓' if r.passed else '✗'} {r.name}" for r in checks.results]
    if change.sensitive:
        lines += ["", "> 민감 경로를 바꿨습니다: " + ", ".join(f"`{p}`" for p in change.sensitivePaths[:20])]
    if issue is not None:
        lines += ["", f"Refs #{issue}"]
    return "\n".join(lines).rstrip() + "\n"


def _issue_number(ctx: StepContext) -> int | None:
    value = ctx.run_inputs.get("issue")
    return value if isinstance(value, int) and value > 0 else None


def _check_inputs(inputs: dict[str, Any]) -> tuple[ChangeValue, SpecValue | None] | Failed:
    change = parse_input(ChangeValue, inputs.get("change"))
    raw_spec, raw_approval = inputs.get("spec"), inputs.get("approval")
    spec = parse_input(SpecValue, raw_spec) if raw_spec is not None else None
    approval = parse_input(ApprovalValue, raw_approval) if raw_approval is not None else None
    if (
        change is None
        or (raw_spec is not None and spec is None)
        or (raw_approval is not None and approval is None)
    ):
        return Failed(StepErrorCode.INVALID_INPUT, "변경·설계·승인 입력이 올바르지 않습니다")
    if not change.baseBranch:
        return Failed(
            StepErrorCode.INVALID_INPUT, "변경에 기본 브랜치가 없습니다(ai.implement가 낸 변경이어야 합니다)"
        )
    if approval is not None and not approval.approved:
        return Failed(StepErrorCode.INVALID_INPUT, "반려된 변경은 PR로 올리지 않습니다")
    if change.sensitive and approval is None:
        return Failed(
            StepErrorCode.SENSITIVE_CHANGE, "민감 경로를 바꾼 변경은 사람 승인을 연결해야 PR을 엽니다"
        )
    return change, spec


async def execute(ctx: StepContext, params: Params, inputs: dict[str, Any]) -> NodeResult:
    checked = _check_inputs(inputs)
    if isinstance(checked, Failed):
        return checked
    change, spec = checked
    repo_dir = ctx.work_dir / "repo"
    if not repo_dir.is_dir():
        return Failed(StepErrorCode.INVALID_INPUT, "가져온 레포가 작업 폴더에 없습니다")
    issue = _issue_number(ctx)
    doc: str | None = None
    if params.docPath:
        if spec is None:
            return Failed(StepErrorCode.INVALID_INPUT, "설계 문서를 넣으려면 설계 입력을 연결해야 합니다")
        if issue is None and "{number}" in params.docPath:
            return Failed(StepErrorCode.INVALID_INPUT, "이슈 번호가 없어 설계 문서 경로를 만들 수 없습니다")
        doc = render_doc_path(params.docPath, issue or 0)
    github = GitHub(ctx)
    try:
        head = await _prepare(github, repo_dir, change)
        if head is None:
            return Failed(StepErrorCode.INVALID_INPUT, "작업 브랜치가 변경의 머리 커밋과 다릅니다")
        head = await _publish(github, repo_dir, change, head, doc, spec, issue)
        url = await _open(github, change, spec, issue, doc, params.draft)
    except GitHubError as error:
        return github_failure(error)
    except DocPathConflict:
        return Failed(StepErrorCode.INVALID_INPUT, "설계 문서 경로가 레포의 파일·폴더와 겹쳐 쓸 수 없습니다")
    except SecretInChange as leak:
        return secret_failure(leak.findings)
    match = PR_URL.search(url)
    ctx.log("worker", f"PR을 열었습니다: {url}")
    value = PrValue(
        url=url,
        number=int(match.group(1)) if match else 0,
        branch=change.branch,
        repo=change.repo,
        headSha=head,
        baseBranch=change.baseBranch,
        sensitive=change.sensitive,
        localChecks=change.checks,
        docCommit=doc is not None,
        docPath=doc or "",
    )
    return Succeeded({"pr": value.model_dump(mode="json")})


async def _prepare(github: GitHub, repo_dir: Any, change: ChangeValue) -> str | None:
    await github.git(["check-ref-format", "--branch", change.branch], repo_dir)
    await github.git(["checkout", "-q", change.branch], repo_dir)
    head = (await github.git(["rev-parse", "HEAD"], repo_dir)).text.strip()
    return head if head == change.headSha else None


async def _publish(
    github: GitHub,
    repo_dir: Any,
    change: ChangeValue,
    head: str,
    doc: str | None,
    spec: SpecValue | None,
    issue: int | None,
) -> str:
    """(설계 문서를 커밋하고) 비밀값을 다시 본 뒤 push한다. 올린 머리 커밋을 돌려준다."""
    if doc is not None and spec is not None:
        head = await _commit_doc(github, repo_dir, doc, spec, issue, change.repo)
    await guard_secrets(github, repo_dir, [change.baseSha, head])
    await github.git(["push", "origin", f"HEAD:refs/heads/{change.branch}"], repo_dir, with_token=True)
    github.ctx.log("worker", f"{change.branch} 브랜치를 push했습니다({head[:12]})")
    return head


async def _commit_doc(
    github: GitHub, repo_dir: Any, relative: str, spec: SpecValue, issue: int | None, repo: str
) -> str:
    target = safe_target(repo_dir, relative)
    if target is None:
        raise GitHubError("git", "레포의 문서 경로가 링크라 설계 문서를 쓰지 않았습니다")
    url = f"https://github.com/{repo}/issues/{issue}" if issue else ""
    write_doc(target, design_document(issue or 0, url, spec))
    await github.git(["add", "--", relative], repo_dir)
    message = f"docs: 설계 문서\n\n{_one_line(spec.title, 200)}\n"
    await github.git([*IDENTITY, "commit", "-q", "--no-verify", "-m", message], repo_dir)
    return (await github.git(["rev-parse", "HEAD"], repo_dir)).text.strip()


async def _existing(github: GitHub, change: ChangeValue) -> str | None:
    """이 브랜치로 이미 열린 PR(되돌림 회차에서 다시 돌 때). 있으면 주소."""
    args = ["pr", "list", "--repo", change.repo, "--head", change.branch, "--state", "open"]
    found = await github.gh_json([*args, "--json", "url", "--limit", "5"])
    urls = [item.get("url") for item in found if isinstance(item, dict)] if isinstance(found, list) else []
    return next((u for u in urls if isinstance(u, str) and PR_URL.search(u)), None)


async def _open(
    github: GitHub,
    change: ChangeValue,
    spec: SpecValue | None,
    issue: int | None,
    doc: str | None,
    draft: bool,
) -> str:
    existing = await _existing(github, change)
    if existing is not None:
        github.ctx.log("worker", "이 브랜치의 PR이 이미 열려 있어 새 커밋만 올렸습니다")
        return existing
    args = ["pr", "create", "--repo", change.repo, "--head", change.branch, "--base", change.baseBranch]
    args += ["--title", pr_title(change, spec), "--body-file", "-"] + (["--draft"] if draft else [])
    out = await github.gh(args, stdin=pr_body(change, spec, issue, doc).encode("utf-8"))
    url = next((line.strip() for line in reversed(out.lines) if PR_URL.search(line)), "")
    if not url:
        raise GitHubError("github", "PR 주소를 받지 못했습니다")
    return url


DEFINITION = NodeDefinition(
    NodeSpec(
        type="github.pr",
        type_version=3,
        title="코드 PR",
        description="구현 브랜치를 push하고 PR을 연다(민감 경로 변경은 사람 승인이 있어야)",
        category="github",
        inputs=(
            Port("change", PortType.CHANGE, "변경"),
            Port("spec", PortType.SPEC, "설계", required=False),
            Port("approval", PortType.APPROVAL, "승인", required=False),
        ),
        outputs=(Port("pr", PortType.PR, "PR"),),
        params_model=Params,
        permissions=frozenset({Permission.WRITE_REPO, Permission.GITHUB_WRITE}),
        timeout_seconds=600,
        retry_safe=False,
    ),
    execute,
)
