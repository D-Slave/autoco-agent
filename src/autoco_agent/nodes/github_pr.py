"""`github.pr`: 승인된 설계를 새 브랜치의 `docs/agent/issue-<번호>.md`로 커밋·push하고 PR을 연다.

- 안전 규칙: 승인(approved = true) 입력이 없으면 아무것도 하지 않는다.
- 레포 안 경로가 링크(`docs`·`docs/agent`·파일)면 쓰지 않는다(레포 내용은 신뢰하지 않는다).
- 다시 하면 안 되는 노드다(push·PR은 두 번 하면 안 됨): 서버가 도중에 멈추면 INTERRUPTED.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.permissions import Permission
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import Failed, NodeDefinition, NodeResult, NodeSpec, Succeeded
from autoco_agent.nodes.common import ApprovalValue, RepoValue, SpecValue, github_failure, parse_input
from autoco_agent.runtime.context import StepContext
from autoco_agent.runtime.github import GitHub, GitHubError

PR_URL = re.compile(r"https://\S+/pull/(\d+)\s*$")
FALLBACK_NAME = "autoco-agent"
FALLBACK_EMAIL = "autoco-agent@users.noreply.github.com"


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="설계 PR")

    branchPrefix: str = Field(
        default="autoco-agent/",
        title="브랜치 앞부분",
        description="새 브랜치 이름 앞에 붙는다(예: autoco-agent/issue-12-…)",
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,39}$",
        max_length=40,
    )
    draft: bool = Field(default=False, title="초안 PR", description="PR을 초안(draft)으로 연다")


def design_document(issue_number: int, issue_url: str, spec: SpecValue) -> str:
    lines = [
        f"# {spec.title.strip()}",
        "",
        f"- 이슈: #{issue_number}" + (f" ({issue_url})" if issue_url else ""),
    ]
    lines += [
        f"- 설계: autoco-agent `ai.design` ({spec.runner})",
        "",
        spec.markdown.strip(),
        "",
        "## 태스크",
        "",
    ]
    for task in spec.tasks:
        lines += [f"### {task.key}. {task.title}", "", task.description.strip(), ""]
        lines += [f"- [ ] {item}" for item in task.acceptanceCriteria]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def safe_target(repo_dir: Path, relative: str) -> Path | None:
    """레포 안의 쓸 경로. 중간 폴더나 파일이 링크·폴더 밖이면 None."""
    current = repo_dir
    for part in Path(relative).parts:
        current = current / part
        if current.is_symlink():
            return None
    resolved = current.resolve()
    if repo_dir.resolve() not in resolved.parents:
        return None
    return current


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
    fd = os.open(path, flags, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)


async def execute(ctx: StepContext, params: Params, inputs: dict[str, Any]) -> NodeResult:
    repo = parse_input(RepoValue, inputs.get("repo"))
    spec = parse_input(SpecValue, inputs.get("spec"))
    approval = parse_input(ApprovalValue, inputs.get("approval"))
    if repo is None or spec is None or approval is None:
        return Failed(StepErrorCode.INVALID_INPUT, "레포·설계·승인 입력이 올바르지 않습니다")
    if not approval.approved:
        return Failed(StepErrorCode.INVALID_INPUT, "승인되지 않은 설계는 PR로 올리지 않습니다")
    number = int(ctx.run_inputs.get("issue") or 0)
    repo_dir = ctx.work_dir / "repo"
    if number < 1 or not repo_dir.is_dir():
        return Failed(StepErrorCode.INVALID_INPUT, "이슈 번호나 복제한 레포가 없습니다")
    branch = f"{params.branchPrefix.rstrip('/')}/issue-{number}-{ctx.run_id[:8]}"
    try:
        url = await _commit_push_open(ctx, repo, spec, number, branch, params.draft)
    except GitHubError as error:
        return github_failure(error)
    match = PR_URL.search(url)
    pr_number = int(match.group(1)) if match else 0
    ctx.log("worker", f"PR을 열었습니다: {url}")
    return Succeeded({"pr": {"url": url, "number": pr_number, "branch": branch}})


async def _commit_push_open(
    ctx: StepContext, repo: RepoValue, spec: SpecValue, number: int, branch: str, draft: bool
) -> str:
    github = GitHub(ctx)
    repo_dir = ctx.work_dir / "repo"
    relative = f"docs/agent/issue-{number}.md"
    await github.git(["check-ref-format", "--branch", branch], repo_dir)
    target = safe_target(repo_dir, relative)
    if target is None:
        raise GitHubError("git", "레포의 docs 경로가 링크라 설계 문서를 쓰지 않았습니다")
    await github.git(["checkout", "-B", branch], repo_dir)
    issue_url = f"https://github.com/{repo.repo}/issues/{number}"
    _write(target, design_document(number, issue_url, spec))
    await github.git(["add", "--", relative], repo_dir)
    await _commit(github, repo_dir, number, spec)
    await github.git(["push", "origin", f"HEAD:refs/heads/{branch}"], repo_dir, with_token=True)
    ctx.log("worker", f"{branch} 브랜치를 push했습니다")
    title = " ".join(f"설계: {spec.title}".split())[:200]
    body = f"이슈 #{number}의 설계 문서입니다(autoco-agent가 만들고 사람이 승인함).\n\nRefs #{number}\n"
    args = ["pr", "create", "--repo", repo.repo, "--head", branch, "--base", repo.defaultBranch]
    args += ["--title", title, "--body-file", "-"] + (["--draft"] if draft else [])
    out = await github.gh(args, stdin=body.encode("utf-8"))
    url = next((line.strip() for line in reversed(out.lines) if PR_URL.search(line)), "")
    if not url:
        raise GitHubError("github", "PR 주소를 받지 못했습니다")
    return url


async def _commit(github: GitHub, repo_dir: Path, number: int, spec: SpecValue) -> None:
    fallback = ["-c", f"user.name={FALLBACK_NAME}", "-c", f"user.email={FALLBACK_EMAIL}"]
    identity = [] if await _has_email(github, repo_dir) else fallback
    message = f"docs: 이슈 #{number} 설계 문서\n\n{' '.join(spec.title.split())[:200]}\n"
    await github.git([*identity, "commit", "-q", "-m", message], repo_dir)


async def _has_email(github: GitHub, repo_dir: Path) -> bool:
    try:
        out = await github.git(["config", "--get", "user.email"], repo_dir)
    except GitHubError:
        return False
    return bool(out.text.strip())


DEFINITION = NodeDefinition(
    NodeSpec(
        type="github.pr",
        type_version=1,
        title="설계 PR",
        description="승인된 설계를 새 브랜치에 docs/agent/issue-<번호>.md로 커밋·push하고 PR을 연다",
        category="github",
        inputs=(
            Port("repo", PortType.REPO, "레포"),
            Port("spec", PortType.SPEC, "설계"),
            Port("approval", PortType.APPROVAL, "승인"),
        ),
        outputs=(Port("pr", PortType.PR, "PR"),),
        params_model=Params,
        permissions=frozenset({Permission.WRITE_REPO, Permission.GITHUB_WRITE}),
        timeout_seconds=600,
        retry_safe=False,
    ),
    execute,
)
