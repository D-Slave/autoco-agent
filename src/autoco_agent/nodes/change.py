"""`change`·`feedback` 포트 값과 구현 결과 모으기(설계 P1 2장·5.1).

- 모델은 샌드박스 안에서 작업 폴더 파일만 고친다(`.git`은 샌드박스가 쓰기를 막는다). 커밋은 작업자가 샌드박스 밖에서,
  훅을 끈 git으로 한다(`GitHub.git`).
- 바뀐 파일을 보고 민감 경로(`.github/` 등)·심볼릭 링크·실행 권한을 표시하고, 크기 상한을 넘으면 실패시킨다.
- 되돌림 지적은 신뢰하지 않는 글이다. 다음 모델 프롬프트에 넣을 때 태그로 감싸고 길이를 자른다.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.registry import Failed
from autoco_agent.nodes.common import tag
from autoco_agent.runtime.github import GitHub

MAX_FILES = 200
MAX_CHANGED_LINES = 50_000
FEEDBACK_ITEMS = 50
FEEDBACK_ITEM_BYTES = 2_000
FEEDBACK_TOTAL_BYTES = 32_000
IDENTITY = ["-c", "user.name=autoco-agent", "-c", "user.email=autoco-agent@users.noreply.github.com"]
SENSITIVE_PREFIXES = (".github/", ".claude/")
SENSITIVE_FILES = frozenset(
    {".autoco-agent.yml", "CODEOWNERS", "CLAUDE.md", "AGENTS.md", ".mcp.json", ".gitmodules"}
)
MODE_SYMLINK = "120000"
MODE_EXECUTABLE = "100755"


class ChangedFile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    path: str
    added: int = 0
    removed: int = 0
    status: Literal["added", "modified", "deleted", "renamed"] = "modified"


class CheckResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    phase: Literal["setup", "check"] = "check"
    passed: bool
    exitCode: int | None = None
    timedOut: bool = False
    durationMs: int = 0
    outputTail: str = ""


class ChecksValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    checkedSha: str
    passed: bool
    results: list[CheckResult] = Field(default_factory=list)


class ChangeValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    repo: str
    branch: str
    # PR을 올릴 기본 브랜치(복제 때 받은 값)
    baseBranch: str = ""
    baseSha: str = Field(pattern=r"^[0-9a-f]{40}$")
    headSha: str = Field(pattern=r"^[0-9a-f]{40}$")
    files: list[ChangedFile] = Field(default_factory=list)
    truncatedFiles: int = 0
    sensitive: bool = False
    sensitivePaths: list[str] = Field(default_factory=list)
    summary: str = ""
    checks: ChecksValue | None = None


class FeedbackItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    path: str | None = None
    line: int | None = None
    severity: Literal["blocker", "major", "minor"] | None = None
    text: str


class FeedbackValue(BaseModel):
    model_config = ConfigDict(extra="ignore")

    source: Literal["review", "checks", "human", "ci"]
    summary: str = ""
    iteration: int = 0
    items: list[FeedbackItem] = Field(default_factory=list, max_length=FEEDBACK_ITEMS)


def _cut(text: str, limit: int) -> str:
    data = text.encode("utf-8")
    return text if len(data) <= limit else data[:limit].decode("utf-8", "ignore") + "…"


def make_feedback(
    source: str, summary: str, items: list[dict[str, Any]], iteration: int = 0
) -> dict[str, Any]:
    """길이를 자른 feedback 값(포트 출력용)."""
    kept: list[dict[str, Any]] = []
    total = 0
    for raw in items[:FEEDBACK_ITEMS]:
        text = _cut(str(raw.get("text") or ""), FEEDBACK_ITEM_BYTES)
        total += len(text.encode("utf-8"))
        if total > FEEDBACK_TOTAL_BYTES:
            break
        kept.append({**raw, "text": text})
    return FeedbackValue.model_validate(
        {
            "source": source,
            "summary": _cut(summary, FEEDBACK_ITEM_BYTES),
            "iteration": iteration,
            "items": kept,
        }
    ).model_dump(mode="json")


def feedback_prompt(feedback: FeedbackValue) -> str:
    """다음 모델에 넘길 지적(태그 안은 데이터)."""
    lines = [f"출처: {feedback.source}", f"요약: {feedback.summary}"]
    for item in feedback.items:
        where = f"{item.path}:{item.line}" if item.path and item.line else (item.path or "")
        level = f"[{item.severity}] " if item.severity else ""
        lines.append(f"- {level}{where} {item.text}".rstrip())
    return tag("feedback", "\n".join(lines))


def is_sensitive(path: str) -> bool:
    return path in SENSITIVE_FILES or path.startswith(SENSITIVE_PREFIXES) or path.endswith("/CODEOWNERS")


def branch_name(run_id: str, run_inputs: dict[str, Any]) -> str:
    issue = run_inputs.get("issue")
    return (
        f"autoco-agent/issue-{issue}-{run_id[:8]}"
        if isinstance(issue, int)
        else f"autoco-agent/run-{run_id[:8]}"
    )


def _split_z(text: str) -> list[str]:
    return [part for part in text.split("\0") if part]


def _parse_raw(out: str) -> list[tuple[str, str, str]]:
    """`git diff --raw -z` → (새 모드, 상태 글자, 경로)."""
    parts = _split_z(out)
    entries: list[tuple[str, str, str]] = []
    for index in range(0, len(parts) - 1, 2):
        meta = parts[index].lstrip(":").split()
        if len(meta) >= 5:
            entries.append((meta[1], meta[4], parts[index + 1]))
    return entries


async def commit_changes(github: GitHub, repo_dir: Any, message: str) -> Failed | None:
    """작업 폴더의 변경을 커밋한다. 바뀐 것이 없으면 CHANGE_EMPTY, 파일이 너무 많으면 CHANGE_TOO_LARGE."""
    await github.git(["add", "-A"], repo_dir)
    staged = _parse_raw(
        (await github.git(["diff", "--cached", "--raw", "-z", "--no-renames"], repo_dir)).text
    )
    if not staged:
        return Failed(StepErrorCode.CHANGE_EMPTY)
    if len(staged) > MAX_FILES:
        return Failed(StepErrorCode.CHANGE_TOO_LARGE, f"바뀐 파일 {len(staged)}개(최대 {MAX_FILES})")
    await github.git([*IDENTITY, "commit", "-q", "--no-verify", "-m", message], repo_dir)
    return None


async def sensitive_paths(github: GitHub, repo_dir: Any, base_sha: str) -> list[str]:
    """base..HEAD에서 바뀐 민감 경로·심볼릭 링크·실행 파일(첫 회차부터 지금까지)."""
    out = (await github.git(["diff", "--raw", "-z", "--no-renames", base_sha, "HEAD"], repo_dir)).text
    return sorted(
        {
            path
            for mode, _s, path in _parse_raw(out)
            if is_sensitive(path) or mode in (MODE_SYMLINK, MODE_EXECUTABLE)
        }
    )


async def describe_change(
    github: GitHub, repo_dir: Any, base_sha: str
) -> tuple[list[dict[str, Any]], int, str]:
    """base..HEAD 변경 파일 목록(최대 MAX_FILES), 잘린 수, HEAD sha. 줄 수 상한을 넘으면 ValueError."""
    head = (await github.git(["rev-parse", "HEAD"], repo_dir)).text.strip()
    numstat = _split_z(
        (await github.git(["diff", "--numstat", "-z", "--no-renames", base_sha, head], repo_dir)).text
    )
    status = _split_z(
        (await github.git(["diff", "--name-status", "-z", "--no-renames", base_sha, head], repo_dir)).text
    )
    kinds = {status[i + 1]: status[i] for i in range(0, len(status) - 1, 2)}
    names = {"A": "added", "D": "deleted", "M": "modified"}
    files: list[dict[str, Any]] = []
    total = 0
    for entry in numstat:
        fields = entry.split("\t")
        if len(fields) != 3:
            continue
        added, removed, path = fields
        lines = (int(added) if added.isdigit() else 0) + (int(removed) if removed.isdigit() else 0)
        total += lines
        files.append(
            {
                "path": path,
                "added": int(added) if added.isdigit() else 0,
                "removed": int(removed) if removed.isdigit() else 0,
                "status": names.get(kinds.get(path, "M")[:1], "modified"),
            }
        )
    if total > MAX_CHANGED_LINES:
        raise ValueError(f"바뀐 줄 {total}개(최대 {MAX_CHANGED_LINES})")
    return files[:MAX_FILES], max(0, len(files) - MAX_FILES), head
